"""Hierarchy-only proof pilot: one whole existing instance cut on a pinned toy.

The original design `examples/hierarchy_toy/hier_toy.sv` is analyzed unchanged in
every context. Full proofs (B0, a short direct H, P under a certified H)
elaborate the original top `hier_top`. The abstract consumer and the connected
replay elaborate `hier_host`: the unchanged `hier_top` as `dut` plus the passive
first-sample monitor that the shared Gray lane established for anchoring, since
a Jasper 2024.12 cover frame cannot require `rst`. The consumer cuts the whole
instance `dut.b` with one task-local `stopat`; all other instances, parent wiring
and original assertions stay. The provider elaborates `hier_b_provider`, which
only re-applies the parent's parameter binding to the same module.

One contract-proof core serves any target Q, either an original P or a helper H
written over `hier_top` nets (the M2 key): abstract consumer Q -> initialized
CEX -> anchored connected replay -> contract request -> independent provider
proof of C -> import -> Q. Candidates arrive through request/resume with exact
byte hashes; this module launches no model, generates nothing and never edits
RTL. A wrong C or H does not refute P; unknown stays unknown.
"""

import argparse
from dataclasses import asdict, dataclass, field
import fcntl
import json
import os
from pathlib import Path
import re
import shutil
from typing import Optional

from . import blocking, gate, generation, helper_flow, runner
from .generation import (
    CONTRACT_CANDIDATES, VECTOR_DIALECT, VECTOR_NAMESPACE, GenerationRequest, digest, json_bytes,
)


ADAPTER = "hierarchy_pilot"
SCHEMA_VERSION = 1
FIXTURE = Path(__file__).resolve().parents[2] / "examples" / "hierarchy_toy"
SEEDED_DIR = FIXTURE / "seeded"
DESIGN, WRAPPERS, LOADER = "hier_toy.sv", "hier_wrappers.sv", "hier.tcl"
SOURCE_PINS = {
    DESIGN: "f38cd22fc8e052fec9150464489d614e3e57ebf647617e0b01930efc69f3673c",
    WRAPPERS: "dfe77d5cb0fec3dac9648a4e23edd23322b888562fadc8247f84d25ed086138d",
    LOADER: "3f43f3e6bd39bd99e7a926a6ad9bac245411f08d7282130cd23b72da049b95bf",
}
REPORT = "hier-report.json"
STATE = "state.json"
CALLS = "calls.jsonl"
CERTIFICATE = "certificate.json"

TOP, HOST, PROVIDER = "hier_top", "hier_host", "hier_b_provider"
DUT, MONITOR, MONITOR_NET = "dut", "anchor", "first_sample"
CUT_INSTANCE = "b"
HOST_CUT = f"{DUT}.{CUT_INSTANCE}"
CUT_MODULE = "hier_phase"
# The one parameter override the provider wrapper exists for, as written in both files.
BINDING = "hier_phase #(.MOD(3)) b ("
CLOCK = "posedge clk"
RESET = (
    "synchronous active-high rst; every context declares clock clk and reset -expression rst; "
    "Jasper asserts rst only during its reset computation, so properties are checked with rst low"
)
ENVIRONMENT = "hier-toy-original-E:free-en:no-assumptions"

TOP_VOCABULARY = {"en": 1, "pb": 2, "pc": 2, "err": 1}
HOST_NAMES = {name: f"{DUT}.{name}" for name in TOP_VOCABULARY}
CONTRACT_VOCABULARY = {"en": 1, "ph": 2}
CONTRACT_TO_HOST = {"en": f"{DUT}.en", "ph": f"{DUT}.pb"}
# Free cut outputs as parent nets: these are what the abstraction invented.
CUT_OUTPUTS = ((f"{DUT}.pb", 2),)
ORIGINAL_TARGETS = {"P_TRUE": "!err", "P_CORR": "pb == pc", "P_FALSE": "!(en && pb == 2'h0)"}
# Each selected target is a separate control; no result is ever aggregated into a
# case-level claim, and the toy as a whole is not safe (P_FALSE is false).
TARGET_ROLES = {
    "P_TRUE": "true control; expected proved",
    "P_CORR": "expected-unresolved limitation control under the cut: no single-cycle C over "
              "b's ports restores the b/c correlation",
    "P_FALSE": "genuinely false control; expected refuted",
    "H": "helper target: seeded diagnostic flag, or bound to an SST-guided helper request (h_binding)",
}
# Arms. B0 and BC never receive a helper; the defaults are those helper-free arms.
ARMS = ("B0", "BH", "BC", "M1", "M2")
HELPER_ARMS = ("BH", "M1", "M2")
MAX_HELPERS = helper_flow.MAX_CANDIDATES
MAX_HELPER_ROUNDS = 2
SST_KIND = "sst"  # the query kind helper_flow.SST_QUERY records
SST_ERROR_REASONS = ("overconstrained", "failed", "aborted", "no_properties")
SST_ROLES = {"proved": "diagnostic_after_proved", "pending": "after_natural_pending"}
LOCAL_PREFIX = "HIER_LOCAL_H_"
PROVIDER_H_PREFIX = "HIER_PROVIDER_H_"
# Provider-private helper vocabulary: the existing provider-wrapper nets (b.ph aliases ph).
# The fixture's provider has no further private state; the names never leave the provider.
PROVIDER_VOCABULARY = dict(CONTRACT_VOCABULARY)
PROVIDER_LOCAL_M1 = ("implemented: a natively pending provider C may be parked, SST-checked and retried "
                     "under provider-private H proved alone in the provider; only C is ever exported")
NATURAL_ROLE = "after_natural_pending"
# A parked C and the C later accepted from it must be the same admitted candidate.
PARKED_IDENTITY = ("id", "text", "host_text", "round", "request_sha256", "response_sha256", "response_copy",
                   "origin", "source_class")

HOST_TRACE = {"clk": 1, "rst": 1, "en": 1, MONITOR_NET: 1,
              f"{DUT}.pb": 2, f"{DUT}.pc": 2, f"{DUT}.err": 1}
HOST_TRACE_NAMES = {"en": "en", "pb": f"{DUT}.pb", "pc": f"{DUT}.pc", "err": f"{DUT}.err"}
TOP_TRACE = {"clk": 1, "rst": 1, "en": 1, "pb": 2, "pc": 2, "err": 1}
PROVIDER_TRACE = {"clk": 1, "rst": 1, "en": 1, "ph": 2}

FULL_KIND = "initialized_hier_full"
CUT_KIND = "initialized_hier_cut"
CONDITIONAL_KIND = "initialized_hier_cut_conditional"
PROVIDER_KIND = "initialized_hier_provider"
REPLAY_KIND = "initialized_hier_replay"
ANCHOR_KIND = "initialized_hier_anchor"
ANCHOR_RESET = "HIER_ANCHOR_RESET"
RST_HELD_LOW = "HIER_RST_HELD_LOW"
# Non-vacuity control: a first_sample frame in the pinned RTL's reset state
# (both phases and err zero) exists. It does not show that every such frame does.
ANCHOR_RESET_COVER = "(!rst && first_sample && dut.pb == 2'h0 && dut.pc == 2'h0 && !dut.err)"
# Declared reset semantics: Jasper holds rst low after its reset computation.
# The anchor rests on this, since first_sample is the previous rst. Must be unreachable.
RST_HELD_LOW_COVER = "rst"
ANCHOR_EXPECTED = {ANCHOR_RESET: "covered", RST_HELD_LOW: "unreachable"}
# Semantic cut control (mechanism overhead, one call per core job, no assumptions):
# after stopat dut.b, b's freed output reaches the value its RTL never produces,
# while the retained dut.c still cannot.
CUT_CONTROL_KIND = "initialized_hier_cut_control"
CUT_FREED = "HIER_CUT_FREED"
CUT_RETAINED = "HIER_CUT_RETAINED"
CUT_CONTROLS = {CUT_FREED: f"{DUT}.pb == 2'h3", CUT_RETAINED: f"{DUT}.pc == 2'h3"}
CUT_EXPECTED = {CUT_FREED: "covered", CUT_RETAINED: "unreachable"}
MECHANISM_OVERHEAD = ("cut_control",)

MAX_EXPRESSION = 160
MAX_FRAMES = 32
MAX_TRACE_BYTES = 262144
ROUTES = ("natural", "forced_diagnostic")
PROVED = ("q_proved_cut_unconditional", "q_proved_under_certified_contracts", "proved_full",
          "p_proved_under_certified_h")

PROJECTION_RULES = (
    "hier_toy.sv is byte-identical in the full, cut, replay and provider contexts",
    "hier_host instantiates the unchanged hier_top as dut with the same free clk/rst/en; its only "
    "other content is the passive first_sample monitor, whose inputs are clk/rst, whose output is "
    "not aliased to any dut net and which no assumption references",
    "the cut is exactly one task-local stopat of the whole instance dut.b; dut.c, dut.w, parent "
    "wiring and the original assertions are retained; no environment stopat; a separate native "
    "cut control shows dut.pb == 3 covered (b's output freed) and dut.pc == 3 unreachable (c kept)",
    "a proof in the cut over-approximates hier_host.dut and hence hier_top: b's outputs become free "
    "inputs and nothing else changes",
    "hier_b_provider holds module hier_phase as instance b with the same #(.MOD(3)) override as "
    "hier_top.b and free clk/rst/en, which are free primary inputs of hier_top as well",
    "C is a single-cycle predicate over b's ports en/ph; it is asserted verbatim in the provider and "
    "assumed in the cut on the parent nets dut.en/dut.pb that alias dut.b.en/dut.b.ph",
    "H over hier_top nets is renamed token by token to dut.<net> in the host and used verbatim in "
    "hier_top",
    "the connected replay is uncut, has no assumption, keeps en free, pins every cut output per "
    "anchored frame and requires the exact target violation at the final frame",
    "the anchor rests on the declared reset semantics (Jasper holds rst low after reset, checked by "
    "cover rst unreachable in every replay) and the passive monitor; no assumption is added",
)


class Refused(ValueError):
    """A gate refused to continue. The job keeps whatever it already recorded."""


# --- single-cycle expression grammar --------------------------------------------

TOKEN = re.compile(
    r"(?P<space>[ \t]+)"
    r"|(?P<op>&&|\|\||==|!=|<<|>>|<=|>=|[!~&|^()<>])"
    r"|(?P<sized>[0-9]+'[bh][0-9a-f]+)"
    r"|(?P<number>[0-9]+(?![0-9']))"
    r"|(?P<name>[A-Za-z_][A-Za-z0-9_]*)",
    flags=re.ASCII,
)
BINARY = {"||": 1, "&&": 2, "|": 3, "^": 4, "&": 5, "==": 6, "!=": 6,
          "<": 7, "<=": 7, ">": 7, ">=": 7, "<<": 8, ">>": 8}
# Relational comparisons are admitted for helpers only: the contract request uses the
# shared vector dialect, whose validator refuses them, so C grammar stays unchanged.
RELATIONAL = ("<", "<=", ">", ">=")
GRAMMAR = {
    "shape": "one single-cycle Boolean expression; no temporal, sequence or SVA syntax",
    "max_characters": MAX_EXPRESSION,
    "operators": ["!", "~", "<<", ">>", "==", "!=", "&", "^", "|", "&&", "||", "(", ")"],
    "precedence": "SystemVerilog: unary, shifts, equality, &, ^, |, &&, ||",
    "literals": ["sized lowercase hex or binary of width 1 or 2, e.g. 2'h3, 1'b0",
                 "a bare shift amount below the shifted operand's width"],
    "width_rule": "operands of ==, !=, &, ^ and | must have equal declared widths; the whole "
                  "expression must be one bit wide",
    "refused": ["signals outside context.contract_interface", "bit or part selects", "calls",
                "assignments", "comments", "implication, sequence or temporal operators",
                "SVA directives and any Tcl"],
    "sampling": "checked at every posedge clk of an initialized trace with rst low, verbatim, "
                "with no added guard, in the provider and as an assumption in the cut",
}
HELPER_GRAMMAR = dict(
    GRAMMAR,
    operators=["!", "~", "<<", ">>", "<", "<=", ">", ">=", "==", "!=", "&", "^", "|", "&&", "||",
               "(", ")"],
    precedence="SystemVerilog: unary, shifts, relational, equality, &, ^, |, &&, ||",
    width_rule="operands of <, <=, >, >=, ==, !=, &, ^ and | must have equal declared widths; "
               "the whole expression must be one bit wide",
    refused=["signals outside context.helper_vocabulary", "bit or part selects", "arithmetic",
             "conditional expressions", "calls", "assignments", "comments",
             "implication, sequence or temporal operators", "SVA directives and any Tcl"],
)


def _mask(width):
    return (1 << width) - 1


class _Parser:
    def __init__(self, tokens, vocabulary, relational=False):
        self.tokens, self.vocabulary, self.position = tokens, vocabulary, 0
        self.relational = relational

    def peek(self):
        return self.tokens[self.position] if self.position < len(self.tokens) else None

    def take(self):
        token = self.peek()
        if token is None:
            raise ValueError("Incomplete expression")
        self.position += 1
        return token

    def binary(self, level):
        left = self.unary()
        while True:
            token = self.peek()
            if token is None or token[0] != "op" or BINARY.get(token[1], 0) < level:
                return left
            operator = self.take()[1]
            if operator in RELATIONAL and not self.relational:
                raise ValueError(f"Operator {operator} is not admitted in this grammar")
            if operator in ("<<", ">>"):
                kind, text = self.take()
                if kind != "number":
                    raise ValueError("A shift amount must be a bare number")
                left = ("bin", operator, left, ("num", int(text)))
            else:
                left = ("bin", operator, left, self.binary(BINARY[operator] + 1))

    def unary(self):
        kind, text = self.take()
        if kind == "op" and text in ("!", "~"):
            return ("not" if text == "!" else "inv", self.unary())
        if kind == "op" and text == "(":
            inner = self.binary(1)
            if self.take() != ("op", ")"):
                raise ValueError("Unbalanced parentheses")
            return inner
        if kind == "name":
            if text not in self.vocabulary:
                raise ValueError(f"Signal {text} is outside the declared vocabulary")
            return ("name", text)
        if kind == "sized":
            width, _, rest = text.partition("'")
            value = int(rest[1:], 16 if rest[0] == "h" else 2)
            if not 1 <= int(width) <= 2 or value >> int(width):
                raise ValueError(f"Literal {text} has an undeclared width or does not fit it")
            return ("lit", int(width), value)
        raise ValueError(f"Unexpected token {text!r}")


def _width(node, vocabulary):
    kind = node[0]
    if kind == "name":
        return vocabulary[node[1]]
    if kind == "lit":
        return node[1]
    if kind == "not":
        _width(node[1], vocabulary)
        return 1
    if kind == "inv":
        return _width(node[1], vocabulary)
    operator, left, right = node[1:]
    left_width = _width(left, vocabulary)
    if operator in ("<<", ">>"):
        if not 1 <= right[1] < left_width:
            raise ValueError("Shift amount must be below the shifted operand's width")
        return left_width
    right_width = _width(right, vocabulary)
    if operator in ("&&", "||"):
        return 1
    if left_width != right_width:
        raise ValueError(f"Operands of {operator} have different widths {left_width}/{right_width}")
    return 1 if operator in ("==", "!=", *RELATIONAL) else left_width


def _value(node, values, vocabulary):
    kind = node[0]
    if kind == "name":
        return values[node[1]]
    if kind in ("lit", "num"):
        return node[-1]
    if kind == "not":
        return int(not _value(node[1], values, vocabulary))
    if kind == "inv":
        return ~_value(node[1], values, vocabulary) & _mask(_width(node[1], vocabulary))
    operator, left, right = node[1:]
    a, b = _value(left, values, vocabulary), _value(right, values, vocabulary)
    if operator == "&&":
        return int(bool(a) and bool(b))
    if operator == "||":
        return int(bool(a) or bool(b))
    if operator == "==":
        return int(a == b)
    if operator == "!=":
        return int(a != b)
    if operator in RELATIONAL:
        return int({"<": a < b, "<=": a <= b, ">": a > b, ">=": a >= b}[operator])
    width = _width(left, vocabulary)
    return {"<<": a << b, ">>": a >> b, "&": a & b, "^": a ^ b, "|": a | b}[operator] & _mask(width)


@dataclass(frozen=True)
class Expression:
    """An admitted predicate, its tokens and the vocabulary that admitted it."""

    text: str
    tokens: tuple
    names: tuple
    tree: tuple
    vocabulary: tuple

    def render(self, mapping=None):
        """The verbatim text, or a token-by-token renaming of the signal names."""
        if mapping is None:
            return self.text
        return " ".join(mapping[text] if kind == "name" else text for kind, text in self.tokens)

    def holds(self, values):
        return bool(_value(self.tree, values, dict(self.vocabulary)))


def admit(text, vocabulary, relational=False):
    """Admit one expression under a declared name->width vocabulary, or raise."""
    if not isinstance(text, str) or not text.strip() or len(text) > MAX_EXPRESSION:
        raise ValueError(f"Expected nonempty text of at most {MAX_EXPRESSION} characters")
    tokens, position = [], 0
    while position < len(text):
        match = TOKEN.match(text, position)
        if match is None:
            raise ValueError(f"Unsupported token at offset {position}")
        position = match.end()
        if match.lastgroup != "space":
            tokens.append((match.lastgroup, match.group()))
    parser = _Parser(tokens, vocabulary, relational)
    tree = parser.binary(1)
    if parser.peek() is not None:
        raise ValueError(f"Unexpected trailing token {parser.peek()[1]!r}")
    if _width(tree, vocabulary) != 1:
        raise ValueError("The whole expression must be one bit wide")
    names = tuple(sorted({text for kind, text in tokens if kind == "name"}))
    return Expression(text, tuple(tokens), names, tree, tuple(sorted(vocabulary.items())))


def literal(width, value):
    return f"{width}'h{value:x}"


# --- targets ----------------------------------------------------------------------

@dataclass(frozen=True)
class Target:
    """Q of the core: an original P, or a helper H over hier_top nets."""

    kind: str
    name: str
    body: str
    origin: str

    @property
    def expression(self):
        return admit(self.body, TOP_VOCABULARY, relational=self.kind == "helper")

    def native(self, top):
        if self.kind == "helper":
            return self.name
        return f"{TOP}.{self.name}" if top == TOP else f"{HOST}.{DUT}.{self.name}"

    def violation(self, mapping=None):
        return f"!({self.expression.render(mapping)})"


def make_target(choice, h_expression=None, h_origin=None):
    if choice in ORIGINAL_TARGETS:
        if h_expression is not None or h_origin is not None:
            raise Refused("An original target takes no helper expression or origin")
        return Target("original", choice, ORIGINAL_TARGETS[choice], "original_design")
    if choice != "H":
        raise Refused(f"Unknown target {choice!r}")
    if not isinstance(h_origin, str) or not h_origin.startswith("seeded-control"):
        # A raw expression can never pose as generated; generated H uses --h-from.
        raise Refused("A raw --h-expression is a seeded diagnostic: --h-origin must start with "
                      "seeded-control; bind a generated H with --h-from/--h-id")
    try:
        admit(h_expression, TOP_VOCABULARY, relational=True)
    except ValueError as error:
        raise Refused(f"Helper expression is not admitted: {error}") from error
    return Target("helper", "HIER_H_" + digest(h_expression.encode())[:16], h_expression, h_origin)


def contract_name(text):
    return "HIER_C_" + digest(text.encode())[:16]


# --- source and code identity ---------------------------------------------------

def review_sources(texts):
    """Static review facts the hash pins freeze; any deviation fails closed."""
    design, wrappers = texts[DESIGN], texts[WRAPPERS]
    if design.count(BINDING) != 1 or wrappers.count(BINDING) != 1:
        raise Refused("The cut instance parameter binding is not identical in design and wrapper")
    if "hier_phase #(.MOD(3)) c (" not in design or "hier_top dut (" not in wrappers:
        raise Refused("Unexpected original hierarchy or host instantiation")
    for name, body in ORIGINAL_TARGETS.items():
        line = f"{name}: assert property (@(posedge clk) disable iff (rst) {body});"
        if design.count(line) != 1:
            raise Refused(f"Original assertion {name} differs from the reviewed body")
    return {"binding": BINDING, "design_contains_binding": True, "wrapper_contains_binding": True,
            "original_assertions": dict(ORIGINAL_TARGETS)}


def code_pins():
    support = Path(runner.__file__).resolve().parents[2] / "support" / "civ.tcl"
    paths = [Path(__file__), Path(runner.__file__), Path(gate.__file__),
             Path(helper_flow.__file__), Path(generation.__file__), Path(blocking.__file__), support]
    return {str(path.resolve()): digest(path.resolve().read_bytes()) for path in paths}


def sha_file(path):
    return digest(Path(path).read_bytes())


# --- trace reading ----------------------------------------------------------------

def raw_bits(value, width):
    """A VCD value as exactly `width` MSB-first 0/1/x/z bits (VCD left-extension), or refuse."""
    bits = value.lower()
    if not bits or set(bits) - set("01xz") or len(bits) > width:
        raise ValueError(f"Value {value!r} is not at most {width} bits of 0/1/x/z")
    return (bits[0] if bits[0] in "xz" else "0") * (width - len(bits)) + bits


def read_trace(text, top, signals, length, raw=False):
    """Rising-edge samples of the named scalar/vector signals under one top.

    Every name must be declared exactly once with its declared width. By default a
    value is an int, or None when any bit is unresolved; the caller decides whether
    that is acceptable. With `raw=True` each value is its exact-width MSB-first
    0/1/x/z string, so the known bits of a partially unknown vector survive (never
    zero-filled), or None when the signal was never assigned.
    """
    helper_flow.declared_trace_paths(text)
    wanted = {f"{top}.{name}": name for name in signals}
    identifiers, scope = {}, []
    lines = text.splitlines()
    index = 0
    for index, line in enumerate(lines):
        words = line.split()
        if not words:
            continue
        if words[0] == "$scope":
            scope.append(words[2])
        elif words[0] == "$upscope":
            scope.pop()
        elif words[0] == "$var":
            name = wanted.get(".".join(scope + [words[4]]))
            if name is not None:
                if words[2] != str(signals[name]) or name in identifiers:
                    raise ValueError(f"Expected one {signals[name]}-bit declaration of {name}")
                identifiers[name] = words[3]
        elif words[0] == "$enddefinitions":
            break
    missing = sorted(set(signals) - set(identifiers))
    if missing:
        raise ValueError(f"Trace omits required declarations: {missing}")
    values, samples, previous, block = {}, [], 0, False

    def value(name):
        bits = values.get(identifiers[name])
        if bits is None:
            return None
        if raw:
            return raw_bits(bits, signals[name])
        return int(bits, 2) if set(bits) <= {"0", "1"} else None

    def close():
        nonlocal previous
        if not block:
            return
        level = values.get(identifiers["clk"])
        level = int(level) if level in ("0", "1") else None
        if level not in (0, 1):
            raise ValueError("Expected a resolved trace clock")
        if level == 1 and previous == 0:
            samples.append({name: value(name) for name in signals if name != "clk"})
        previous = level

    for line in lines[index + 1:]:
        token = line.strip()
        if not token or token.startswith("$"):
            continue
        if token.startswith("#"):
            close()
            block = True
        elif token[0] in "01xXzZ":
            values[token[1:]] = token[0]
        elif token[0] in "bB":
            bits, identifier = token[1:].split()
            values[identifier] = bits
    close()
    if not 1 <= length <= MAX_FRAMES or len(samples) != length:
        raise ValueError(f"Expected {length} sampled frames within {MAX_FRAMES}, read {len(samples)}")
    return tuple(samples)


def top_values(sample):
    """hier_top nets from one host-trace sample; en is the host input wired to dut.en."""
    return {name: sample[HOST_TRACE_NAMES[name]] for name in TOP_VOCABULARY}


def check_cut_samples(samples, target):
    """Anchoring and endpoint checks on the cut trace itself; never repaired."""
    for index, sample in enumerate(samples):
        if any(value is None for value in sample.values()):
            raise ValueError(f"Frame {index} has an unresolved value")
        if sample["rst"] != 0:
            raise ValueError("Every sampled frame must keep rst low")
        if sample[MONITOR_NET] != (1 if index == 0 else 0):
            raise ValueError("The monitor does not mark exactly the first frame as initialized")
    holds = [target.expression.holds(top_values(sample)) for sample in samples]
    if holds[-1] or not all(holds[:-1]):
        raise ValueError("The target does not first fail at the final frame")


def replay_cover(target, samples):
    """Anchored frames pinning every free cut output, with the violation at the end."""
    frames = []
    for index, sample in enumerate(samples):
        terms = ["!rst", MONITOR_NET if index == 0 else "!" + MONITOR_NET]
        terms += [f"{net} == {literal(width, sample[net])}" for net, width in CUT_OUTPUTS]
        if index == len(samples) - 1:
            terms.append(target.violation(HOST_NAMES))
        frames.append("(" + " && ".join(terms) + ")")
    return " ##1 ".join(frames)


# --- native scripts --------------------------------------------------------------

def _tails(names):
    return "{" + " ".join(sorted(names)) + "}"


def original_asserts(top):
    return [Target("original", name, body, "").native(top) for name, body in ORIGINAL_TARGETS.items()]


def host_probe():
    return ["hier_require_uncut", "hier_context host",
            f"hier_instance {DUT}", f"hier_instance {MONITOR}", f"hier_instance {HOST_CUT}",
            *(f"hier_signal {name}" for name in
              (f"{DUT}.pb", f"{HOST_CUT}.ph", f"{HOST_CUT}.en", MONITOR_NET))]


def prove_lines(target, kind, stem, signals):
    return [f"set reason [civ::prove {target} {kind} -prefer_shortest -time_limit $::hier_limit]",
            f'if {{$reason eq "cex"}} {{hier_export {target} {stem} {{{" ".join(signals)}}}}}']


def supports(count):
    return [f"HIER_SUPPORT_{i}" for i in range(count)]


def target_asserts(target, top):
    return original_asserts(top) + ([target.name] if target.kind == "helper" else [])


def inventory(asserts, assumes=(), covers=()):
    """Native inventory gates; a mismatch errors the run, so it can never be clean."""
    return [f"hier_require_tails assert {_tails(asserts)}", f"hier_require_tails assume {_tails(assumes)}",
            f"hier_require_tails cover {_tails(covers)}"]


def full_body(target, assumptions):
    body = ["hier_require_uncut"]
    body += [f"assume -name {name} {{{text}}}" for name, text in zip(supports(len(assumptions)), assumptions)]
    if target.kind == "helper":
        body.append(f"assert -name {target.name} {{{target.body}}}")
    body += inventory(target_asserts(target, TOP), supports(len(assumptions))) + ["hier_context full"]
    return body + prove_lines(target.native(TOP), FULL_KIND, "full-cex", TOP_TRACE)


def local_names(count):
    return [f"{LOCAL_PREFIX}{i}" for i in range(count)]


def cut_assumptions(contracts, local_helpers=()):
    """Certified C first, then consumer-local H proved in this same cut under that C."""
    lines = [f"assume -name {name} {{{c['host_text']}}}" for name, c in zip(supports(len(contracts)), contracts)]
    lines += [f"assume -name {name} {{{h['host_text']}}}"
              for name, h in zip(local_names(len(local_helpers)), local_helpers)]
    return lines, supports(len(contracts)) + local_names(len(local_helpers))


def consumer_body(target, contracts, local_helpers=()):
    body = host_probe()
    assumes, names = cut_assumptions(contracts, local_helpers)
    body += assumes
    if target.kind == "helper":
        body.append(f"assert -name {target.name} {{{target.expression.render(HOST_NAMES)}}}")
    # The inventory is final before the cut, so precut/postcut snapshots record it.
    body += inventory(target_asserts(target, HOST), names) + [f"hier_cut {HOST_CUT}"]
    kind = CONDITIONAL_KIND if names else CUT_KIND
    return body + prove_lines(target.native(HOST), kind, "cut-cex", HOST_TRACE)


def sst_query(native, signals):
    """The tested shared SST step query, unchanged, then the same SST trace with the
    named projection signals added (the blocking gate's witness source)."""
    return [f"set target {{{native}}}", "set sst_seconds [string trimright $::hier_limit s]",
            *helper_flow.SST_QUERY.strip("\n").splitlines(),
            "foreach civ_id [get_property_info -list trace_id $target] {",
            "    if {![string is integer -strict $civ_id]} {continue}",
            "    set civ_info [get_trace_info $civ_id]",
            '    if {[dict get $civ_info tag] ne "SST"} {continue}',
            "    visualize -violation -property $target -trace_id $civ_id",
            f"    foreach civ_sig {{{' '.join(signals)}}} {{visualize -add_sig $civ_sig}}",
            "    visualize -save -vcd cti-signals.vcd -force",
            "    civ::emit [dict create event hier_sst_signals trace_id $civ_id waveform cti-signals.vcd "
            "length [dict get $civ_info length]]",
            "    break", "}"]


def full_sst_body(target, assumptions):
    """SST of an original P in hier_top, assuming only certified H (round 2)."""
    names = supports(len(assumptions))
    body = ["hier_require_uncut"]
    body += [f"assume -name {name} {{{text}}}" for name, text in zip(names, assumptions)]
    body += inventory(original_asserts(TOP), names) + ["hier_context full"]
    return body + sst_query(target.native(TOP), TOP_TRACE)


def cut_sst_body(target, contracts, local_helpers=()):
    """SST of Q in the same cut and certified C (plus certified local H in round 2)."""
    assumes, names = cut_assumptions(contracts, local_helpers)
    body = host_probe() + assumes + inventory(original_asserts(HOST), names) + [f"hier_cut {HOST_CUT}"]
    return body + sst_query(target.native(HOST), HOST_TRACE)


def replay_covers(name, cover):
    return {ANCHOR_RESET: ANCHOR_RESET_COVER, RST_HELD_LOW: RST_HELD_LOW_COVER, name: cover}


def replay_body(name, cover):
    covers = replay_covers(name, cover)
    body = host_probe()
    body += [f"cover -name {key} {{{text}}}" for key, text in covers.items()]
    body += inventory(original_asserts(HOST), (), covers) + ["hier_context replay"]
    body += [f"civ::prove {ANCHOR_RESET} {ANCHOR_KIND} -time_limit $::hier_limit",
             f"civ::prove {RST_HELD_LOW} {ANCHOR_KIND} -time_limit $::hier_limit",
             f"civ::prove {name} {REPLAY_KIND} -time_limit $::hier_limit"]
    return body


def cut_control_body():
    """The same host and whole-instance cut as the consumer, with no assumption."""
    body = host_probe()
    body += [f"cover -name {key} {{{text}}}" for key, text in CUT_CONTROLS.items()]
    body += inventory(original_asserts(HOST), (), CUT_CONTROLS) + [f"hier_cut {HOST_CUT}"]
    return body + [f"civ::prove {key} {CUT_CONTROL_KIND} -time_limit $::hier_limit" for key in CUT_CONTROLS]


def render_script(job, top, body, time_limit, setup=True):
    """The exact bytes of one phase script; resumed claims are re-rendered against them.

    `setup=False` omits the initialized `hier_setup` so the body can declare its own
    (uninitialized) context; only the blocking gate's CTI contexts use it.
    """
    return "\n".join([
        f"source {runner.tcl_string(Path(job) / LOADER)}", *([f"hier_setup {top}"] if setup else []),
        f"set ::hier_limit {time_limit:g}s", *body, f"report -json -file {REPORT}", "",
    ]).encode()


# --- pre-proof blocking gate (civ.blocking) -------------------------------------
# One native call per candidate batch: a baseline cover of the driving witness, one
# cover per candidate and (labelled, informational only) one joint cover. Only an
# individually `blocked` candidate is eligible for its independent proof; a false
# candidate may block and is then rejected by that proof. Blocking never certifies.

GATE_KIND = "blocking_gate"
GATE_RST = "CIV_BLK_CTL_RST"          # initialized anchor control: rst held low
SST_PREFIX_FRAMES = 1                 # `-sst 2`: the hypothesis holds on frame 0 only
# State bits the uninitialized readback must list, all X, read before any cut. Counts are
# source-derived; only names the tool itself reports are compared, none are assumed.
# hier_top: b.ph[1:0], c.ph[1:0], w.err = 5 (native-validated by probe v2 B).
# hier_b_provider: b.ph[1:0] = 2. hier_host: hier_top's 5 + the monitor's first_sample = 6.
# The provider and host counts await a native control.
GATE_STATE_BITS = {TOP: 5, PROVIDER: 2, HOST: 6}
EMPTY_INIT = "empty.init"
SST_SIGNALS = {"full": TOP_TRACE, "cut": HOST_TRACE, "provider": PROVIDER_TRACE}


def gate_bits(value, width):
    """An int sample as MSB-first bits; an unresolved sample stays None (never zero-filled)."""
    return None if value is None else format(value, f"0{width}b")


def uninitialized_setup(job, top):
    """The same design and clock with no reset initialization (CTI starts are free)."""
    quote = runner.tcl_string
    return [f"analyze -sv {quote(Path(job) / DESIGN)}", f"analyze -sv {quote(Path(job) / WRAPPERS)}",
            f"elaborate -top {top}", "clock clk", f"reset -init_state {quote(Path(job) / EMPTY_INIT)}",
            "civ::limits"]


def init_readback():
    """The tool's own initial-state lists (probe v2 B/C shape); audited, never assumed."""
    return ["foreach {civ_cmd civ_ev} {{-x_value -bit_blast} blk_init_x {-all -bit_blast} blk_init_all} {",
            "    foreach civ_entry [get_reset_info {*}$civ_cmd] {",
            "        lassign $civ_entry civ_s civ_v",
            "        civ::emit [dict create event $civ_ev signal $civ_s value $civ_v]",
            "    }", "}"]


def init_problems(events, top):
    xs = {e.get("signal") for e in events if e.get("event") == "blk_init_x"}
    alls = {e.get("signal") for e in events if e.get("event") == "blk_init_all"}
    expected = GATE_STATE_BITS[top]
    if not alls or xs != alls or len(alls) != expected:
        return [f"initial state of {top} is not exactly its free state bits, all X ({len(xs)} X of {len(alls)})"]
    return []


def split_cover_lines(witness, plan, seconds, controls=()):
    """`civ.blocking` cover declarations and prove lines, plus optional context controls."""
    lines = blocking.cover_lines(witness, plan, kind=GATE_KIND, seconds=seconds)
    covers = [line for line in lines if line.startswith("cover ")]
    proves = [line for line in lines if not line.startswith("cover ")]
    covers += [f"cover -name {name} {{{text}}}" for name, text in controls]
    proves += [f"civ::prove {name} {GATE_KIND} -time_limit {seconds}s" for name, _ in controls]
    return covers, proves, list(plan) + [name for name, _ in controls]


def provider_names(count):
    return [f"{PROVIDER_H_PREFIX}{i}" for i in range(count)]


def provider_prefix(name, text, helpers=()):
    """The provider wrapper with one assertion, assuming only proved provider-private H."""
    names = provider_names(len(helpers))
    return ["hier_require_uncut", f"hier_instance {CUT_INSTANCE}",
            *(f"hier_signal {n}" for n in ("ph", f"{CUT_INSTANCE}.ph", f"{CUT_INSTANCE}.en")),
            *(f"assume -name {n} {{{h['text']}}}" for n, h in zip(names, helpers)),
            f"assert -name {name} {{{text}}}", *inventory((name,), names), "hier_context provider"]


def provider_sst_body(name, text, helpers=()):
    return provider_prefix(name, text, helpers) + sst_query(name, PROVIDER_TRACE)


def provider_body(name, text, helpers=()):
    body = provider_prefix(name, text, helpers)
    return body + prove_lines(name, PROVIDER_KIND, "provider-cex", PROVIDER_TRACE)


# --- native evidence checks ------------------------------------------------------

def _one(events, kind, **match):
    rows = [e for e in events if e.get("event") == kind and all(e.get(k) == v for k, v in match.items())]
    if len(rows) != 1:
        raise Refused(f"Expected one {kind} record for {match}, found {len(rows)}")
    return rows[0]


def _words(value):
    return sorted(str(value).split())


def check_context(events, phase, *, asserts, assumes=(), covers=(), stopats=()):
    record = _one(events, "hier_context", phase=phase)
    if record.get("fastest_clocks") != "clk" or record.get("task_clock") != "":
        raise Refused(f"Unexpected clocking at {phase}")
    if "clk" not in str(record.get("clock_config", "")).split():
        raise Refused(f"Clock configuration at {phase} does not declare clk")
    if (_words(record.get("asserts")) != sorted(asserts)
            or _words(record.get("assumes")) != sorted(assumes)
            or _words(record.get("covers")) != sorted(covers)
            or _words(record.get("stopats")) != sorted(stopats)
            or _words(record.get("env_stopats"))):
        raise Refused(f"Unexpected property or stopat inventory at {phase}")
    if not set(_words(record.get("stopats_user"))) <= set(stopats):
        raise Refused(f"Unexpected user stopat at {phase}")
    return record["clock_config"]


def check_instance(events, instance, inputs, outputs, module=None):
    record = _one(events, "hier_instance", instance=instance)
    if _words(record.get("inputs")) != sorted(inputs) or _words(record.get("outputs")) != sorted(outputs):
        raise Refused(f"Unexpected port roster for {instance}")
    if module is not None and (record.get("module") != module or _words(record.get("parameters"))):
        raise Refused(f"Unexpected module or parameters for {instance}")
    if module is None:
        # A uniquified parameterized name must still be the reviewed module and
        # carry the MOD parameter; equality across contexts is checked by callers.
        names = re.findall(r"[A-Za-z_][A-Za-z0-9_]*", str(record.get("parameters", "")))
        if not str(record.get("module", "")).startswith(CUT_MODULE) or "MOD" not in names:
            raise Refused(f"Unexpected cut module or parameter roster for {instance}")
    return {"module": record.get("module"), "parameters": record.get("parameters")}


def check_signal(events, name, width, contains=(), excludes=(), port_type=None):
    record = _one(events, "hier_signal", name=name)
    equiv = set(_words(record.get("equiv")))
    if (record.get("width") != str(width) or not {name, *contains} <= equiv or equiv & set(excludes)
            or (port_type is not None and record.get("port_type") != port_type)):
        raise Refused(f"Unexpected width, alias set or direction for {name}")
    return sorted(equiv)


def check_host(events):
    """The reviewed host shape, the passive monitor and the cut instance ports."""
    check_instance(events, DUT, ("clk", "en", "rst"), ("err",), module=TOP)
    check_instance(events, MONITOR, ("clk", "rst"), (MONITOR_NET,), module="hier_first_sample")
    cut = check_instance(events, HOST_CUT, ("clk", "en", "rst"), ("ph",))
    pb = check_signal(events, f"{DUT}.pb", 2, contains=(f"{HOST_CUT}.ph",),
                      excludes=("clk", "rst", "en", MONITOR_NET))
    check_signal(events, f"{HOST_CUT}.ph", 2, port_type="output")
    en = check_signal(events, f"{HOST_CUT}.en", 1, contains=("en", f"{DUT}.en"), port_type="input")
    monitor = check_signal(events, MONITOR_NET, 1, contains=(f"{MONITOR}.{MONITOR_NET}",),
                           excludes=("clk", "rst", "en"))
    if any(name.startswith(DUT + ".") for name in monitor):
        raise Refused("The monitor output aliases a net of the design under verification")
    return dict(cut, cut_instance=HOST_CUT, output_aliases=pb, input_aliases=en, monitor_aliases=monitor)


def check_cut(events, asserts, assumes, covers=()):
    before = check_context(events, "precut", asserts=asserts, assumes=assumes, covers=covers)
    after = check_context(events, "postcut", asserts=asserts, assumes=assumes, covers=covers,
                          stopats=(HOST_CUT,))
    if before != after:
        raise Refused("The cut changed the clock configuration")
    check_context(events, "host", asserts=original_asserts(HOST))
    return after


def free_signal_diff(events):
    """Raw stopat -list_all difference across the cut; recorded for review, not enforced."""
    rows = {phase: set(_words(_one(events, "hier_context", phase=phase).get("free_signals")))
            for phase in ("precut", "postcut")}
    return {"added": sorted(rows["postcut"] - rows["precut"]),
            "removed": sorted(rows["precut"] - rows["postcut"])}


def cover_statuses(events, items):
    """Clean covered/unreachable statuses of named covers, or refuse."""
    statuses = {}
    for key, kind in items:
        event = _one(events, "property", property=key, query_kind=kind)
        status = event.get("status")
        if (status != event.get("validity_status") or status != event.get("raw_reason")
                or event.get("sst") != "0" or event.get("target_bound") != "0"
                or event.get("helper") != "0" or status not in ("covered", "unreachable")):
            raise Refused(f"Cover {key} has no clean covered/unreachable status")
        if status == "covered" and not event.get("trace_id"):
            raise Refused(f"Covered {key} carries no trace id")
        statuses[key] = status
    return statuses


def validated_target(record):
    """Rederive a persisted target's identity from its own fields; never trust the label."""
    try:
        target = Target(**record)
        if target.kind == "original":
            ok = ORIGINAL_TARGETS.get(target.name) == target.body and target.origin == "original_design"
        else:
            ok = (target.kind == "helper" and target.origin.strip()
                  and target.name == "HIER_H_" + digest(target.body.encode())[:16])
        target.expression
    except (TypeError, ValueError, AttributeError):
        ok = False
    if not ok:
        raise Refused("Persisted target does not rederive its own identity")
    return target


# --- native execution --------------------------------------------------------------

def attest(result, script, script_sha256, state):
    """Bind a completed run to the exact generated script and one Jasper version."""
    errors = list(result.get("artifact_errors") or ())
    if result.get("outcome") == "completed":
        run_dir = Path(result["run_dir"])
        if type(result.get("returncode")) is not int or result["returncode"] != 0 or result.get("error"):
            errors.append("Completed native run lacks a clean exit")
        try:
            manifest = json.loads((run_dir / "manifest.json").read_bytes())
            if manifest["script"] != str(script.resolve()) or manifest["script_sha256"] != script_sha256:
                errors.append("Runner manifest does not name the generated script bytes")
        except (OSError, ValueError, TypeError, KeyError):
            errors.append("Missing or invalid runner manifest")
        try:
            version = json.loads((run_dir / REPORT).read_bytes())["version"]
            if not isinstance(version, str) or not version.strip():
                raise ValueError("empty version")
            if state.get("jasper_version") is None and not errors:
                state["jasper_version"] = version
            elif state.get("jasper_version") != version:
                errors.append("Jasper report version differs from this job's version")
        except (OSError, ValueError, TypeError, KeyError):
            errors.append("Missing or invalid Jasper version report")
    return dict(result, artifact_errors=errors)


def _manifest(result):
    try:
        return json.loads((Path(result["run_dir"]) / "manifest.json").read_bytes())
    except (OSError, ValueError, TypeError, KeyError):
        return {}


@dataclass
class Task:
    """Typed result of one native task. Only `proved`/`refuted` carry a verdict."""

    purpose: str
    top: str
    target: str
    kind: str
    run_id: str
    run_dir: str
    verdict: str
    reason: str
    trace: Optional[dict] = None
    boundary: Optional[dict] = None
    covers: dict = field(default_factory=dict)
    script: str = ""

    def link(self):
        """The persisted pointer a later import revalidates against the job's files."""
        return {"script": self.script, "run_dir": self.run_dir, "run_id": self.run_id,
                "purpose": self.purpose, "top": self.top, "target": self.target, "kind": self.kind}


class Pilot:
    """One job directory: pinned inputs, a durable state and the four native tasks."""

    def __init__(self, job, launcher=None, workspace_root=None):
        self.job = Path(job)
        self.launcher = launcher or runner.run
        self.workspace_root = workspace_root
        self.state = None

    # state ---------------------------------------------------------------
    def create(self, mode, target, route, settings, arm):
        if not self.job.is_absolute():
            raise Refused("Use an absolute job directory")
        if route not in ROUTES:
            raise Refused(f"Route must be one of {ROUTES}")
        if arm not in ARMS:
            raise Refused(f"Arm must be one of {ARMS}")
        self.job.mkdir(parents=True, exist_ok=False)
        pins = {}
        for name in (DESIGN, WRAPPERS, LOADER):
            shutil.copyfile(FIXTURE / name, self.job / name)
            pins[name] = sha_file(self.job / name)
        if pins != SOURCE_PINS:
            raise Refused("Fixture bytes differ from the reviewed pins")
        review = review_sources({name: (self.job / name).read_text(encoding="utf-8")
                                 for name in (DESIGN, WRAPPERS)})
        self.state = {
            "schema_version": SCHEMA_VERSION, "adapter": ADAPTER, "mode": mode, "route": route,
            "target": asdict(target), "settings": settings, "source_sha256": pins,
            "code_sha256": code_pins(), "review": review, "environment": ENVIRONMENT,
            "reset": RESET, "clock": CLOCK, "jasper_version": None, "clock_config": {},
            "boundary": None, "phase": "running", "outcome": None, "round": 0,
            "accepted": [], "rejected": [], "witness": None, "pending": None, "history": [],
            "dependencies": [], "target_link": None, "cut_control": None,
            "target_role": TARGET_ROLES["H" if target.kind == "helper" else target.name],
            "arm": arm, "h_binding": None, "provider_local_m1": PROVIDER_LOCAL_M1, "direct_h": None,
        }
        self.save()
        return self.state

    def load(self):
        self.state = json.loads((self.job / STATE).read_bytes())
        if self.state.get("adapter") != ADAPTER or self.state.get("schema_version") != SCHEMA_VERSION:
            raise Refused("Not a hierarchy pilot job")
        self.verify()
        return self.state

    def save(self):
        temporary = self.job / (STATE + ".tmp")
        temporary.write_text(json.dumps(self.state, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        os.replace(temporary, self.job / STATE)

    def verify(self):
        # The persisted roster must be exactly the reviewed pins; a dropped or extra
        # key must not silently skip checking a pinned file.
        if self.state.get("source_sha256") != SOURCE_PINS:
            raise Refused("Persisted source pins differ from the reviewed pin roster")
        for name, sha in SOURCE_PINS.items():
            try:
                actual = sha_file(self.job / name)
            except OSError as error:
                raise Refused(f"Pinned job input unreadable: {name}") from error
            if actual != sha:
                raise Refused(f"Pinned job input changed: {name}")
        if code_pins() != self.state["code_sha256"]:
            raise Refused("Pilot code or support changed since this job started; use its checkout")

    @property
    def target(self):
        return Target(**self.state["target"])

    def transition(self, step, **record):
        self.state["history"].append(dict(record, step=step))
        self.save()

    def finish(self, outcome, **record):
        self.state.update(phase="done", outcome=outcome, pending=None)
        self.transition("finished", outcome=outcome, **record)
        return outcome

    # one native call -----------------------------------------------------
    def call(self, purpose, top, body, setup=True):
        self.verify()
        calls = self.job / "calls"
        calls.mkdir(exist_ok=True)
        sequence = len(list(calls.glob("*.tcl"))) + 1
        script = calls / f"{sequence:03d}-{purpose}.tcl"
        settings = self.state["settings"]
        contents = render_script(self.job, top, body, settings["time_limit"], setup)
        with script.open("xb") as stream:
            stream.write(contents)
        script_sha256 = digest(contents)
        record = {"sequence": sequence, "purpose": purpose, "top": top, "script": str(script),
                  "script_sha256": script_sha256, "engine_jobs": settings["jobs"],
                  "watchdog_seconds": settings["timeout"], "prove_time_limit_seconds": settings["time_limit"],
                  "role": "mechanism_overhead_control" if purpose in MECHANISM_OVERHEAD else "proof_task"}
        try:
            result = self.launcher(script, f"hier-{purpose}", timeout=settings["timeout"],
                                   jobs=settings["jobs"], workspace_root=self.workspace_root)
        except Exception as error:
            self._record_call(dict(record, outcome="launch_failed", error=str(error)))
            raise
        try:
            self.verify()
        except Refused:
            result = dict(result, sources_changed=True)
        result = attest(result, script, script_sha256, self.state)
        manifest = _manifest(result)
        self._record_call(dict(
            record, run_id=result.get("run_id"), run_dir=result.get("run_dir"),
            outcome=result.get("outcome"), artifact_errors=result.get("artifact_errors"),
            sources_changed=bool(result.get("sources_changed")),
            elapsed_seconds=result.get("elapsed_seconds"), queue_seconds=manifest.get("queue_seconds"),
            hostname=manifest.get("hostname"),
            timing_note="runner monotonic span on its own host; never combined with other clocks"))
        self.save()
        return result, script

    def _record_call(self, record):
        with (self.job / CALLS).open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(record, sort_keys=True) + "\n")

    def calls(self):
        path = self.job / CALLS
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]

    def task(self, purpose, top, target, kind, result, script=""):
        verdict = helper_flow.verdict(result, target, kind) if "events" in result else "error"
        mapped = {"proven": "proved", "refuted": "refuted"}.get(verdict, "pending")
        return Task(purpose, top, target, kind, result.get("run_id", ""), result.get("run_dir", ""),
                    mapped, f"native:{verdict}:{result.get('outcome')}", script=str(script))

    def clock(self, top, config):
        known = self.state["clock_config"].setdefault(top, config)
        if known != config:
            raise Refused(f"Clock configuration of {top} changed between runs")

    def bind_trace(self, task, result, stem, top, signals):
        """Bind the exported waveform to the refuting trace; copy it byte for byte."""
        events = result["events"]
        record = _one(events, "property", property=task.target, query_kind=task.kind)
        export = _one(events, "hier_trace", property=task.target)
        if export.get("trace_id") != record.get("trace_id") or export.get("waveform") != stem + ".vcd":
            raise Refused("The exported waveform is not the refuting trace")
        raw = (Path(task.run_dir) / export["waveform"]).read_bytes()
        if not raw or len(raw) > MAX_TRACE_BYTES:
            raise Refused("Missing or oversized waveform")
        copy = self.job / "traces" / f"{Path(task.run_dir).name}-{stem}.vcd"
        copy.parent.mkdir(exist_ok=True)
        copy.write_bytes(raw)
        samples = read_trace(raw.decode("utf-8"), top, signals, int(record["trace_length"]))
        return {"run_waveform": str(Path(task.run_dir) / export["waveform"]), "copy": str(copy),
                "sha256": digest(raw), "trace_id": record["trace_id"],
                "length": int(record["trace_length"]), "samples": list(samples)}

    # the four tasks -------------------------------------------------------
    def full(self, target, assumptions=(), purpose="b0_full"):
        result, script = self.call(purpose, TOP, full_body(target, list(assumptions)))
        return self.evaluate_full(result, script, target, len(assumptions), purpose)

    def evaluate_full(self, result, script, target, count, purpose):
        top = TOP
        task = self.task(purpose, top, target.native(top), FULL_KIND, result, script)
        try:
            self.clock(top, check_context(result["events"], "full", asserts=target_asserts(target, top),
                                          assumes=supports(count)))
            if task.verdict == "refuted":
                task.trace = self.bind_trace(task, result, "full-cex", top, TOP_TRACE)
        except (Refused, ValueError, OSError, KeyError) as error:
            task.verdict, task.reason = "pending", f"evidence_refused: {error}"
        return task

    def cut_control(self):
        """Mechanism-overhead control: native semantics of the whole-instance cut."""
        result, script = self.call("cut_control", HOST, cut_control_body())
        return self.evaluate_cut_control(result, script)

    def evaluate_cut_control(self, result, script):
        task = Task("cut_control", HOST, ",".join(CUT_CONTROLS), CUT_CONTROL_KIND, result.get("run_id", ""),
                    result.get("run_dir", ""), "failed", "", script=str(script))
        try:
            if not helper_flow.clean_result(result):
                raise Refused("Cut control run is not clean")
            task.boundary = check_host(result["events"])
            self.clock(HOST, check_cut(result["events"], original_asserts(HOST), (), CUT_CONTROLS))
            statuses = cover_statuses(result["events"], ((key, CUT_CONTROL_KIND) for key in CUT_CONTROLS))
            task.covers = {"statuses": statuses, "expected": dict(CUT_EXPECTED),
                           "free_signal_diff_unenforced": free_signal_diff(result["events"])}
            if statuses != CUT_EXPECTED:
                raise Refused(f"Cut control statuses {statuses} differ from {CUT_EXPECTED}")
            self.pin_boundary(task.boundary)
            task.verdict, task.reason = "validated", "whole_instance_cut_semantics"
        except (Refused, ValueError, KeyError) as error:
            task.verdict, task.reason = "failed", f"evidence_refused: {error}"
        return task

    def pin_boundary(self, boundary):
        if self.state["boundary"] is None:
            self.state["boundary"] = boundary
        elif self.state["boundary"] != boundary:
            raise Refused("The cut boundary differs from this job's first cut")

    def consumer(self, target, contracts, local_helpers=(), purpose=None):
        purpose = purpose or ("abstract_consumer_conditional" if contracts else "abstract_consumer")
        result, script = self.call(purpose, HOST, consumer_body(target, contracts, local_helpers))
        return self.evaluate_consumer(result, script, target, len(contracts), len(local_helpers), purpose)

    def evaluate_consumer(self, result, script, target, count, local=0, purpose=None):
        purpose = purpose or ("abstract_consumer_conditional" if count else "abstract_consumer")
        kind = CONDITIONAL_KIND if count or local else CUT_KIND
        task = self.task(purpose, HOST, target.native(HOST), kind, result, script)
        try:
            task.boundary = check_host(result["events"])
            self.clock(HOST, check_cut(result["events"], target_asserts(target, HOST),
                                       supports(count) + local_names(local)))
            self.pin_boundary(task.boundary)
            if task.verdict == "refuted":
                task.trace = self.bind_trace(task, result, "cut-cex", HOST, HOST_TRACE)
                check_cut_samples(task.trace["samples"], target)
        except (Refused, ValueError, OSError, KeyError) as error:
            task.verdict, task.reason = "pending", f"evidence_refused: {error}"
        return task

    def replay(self, target, samples):
        cover = replay_cover(target, samples)
        name = "HIER_REPLAY_" + digest(cover.encode())[:16]
        result, script = self.call("connected_replay", HOST, replay_body(name, cover))
        task = Task("connected_replay", HOST, name, REPLAY_KIND, result.get("run_id", ""),
                    result.get("run_dir", ""), "unknown", "", script=str(script))
        task.covers = {"cover": cover}
        try:
            if not helper_flow.clean_result(result):
                raise Refused("Replay run is not clean")
            if check_host(result["events"]) != self.state["boundary"]:
                raise Refused("Replay host differs from the cut boundary")
            check_context(result["events"], "host", asserts=original_asserts(HOST))
            self.clock(HOST, check_context(result["events"], "replay", asserts=original_asserts(HOST),
                                           covers=replay_covers(name, cover)))
            statuses = cover_statuses(result["events"], ((ANCHOR_RESET, ANCHOR_KIND),
                                                         (RST_HELD_LOW, ANCHOR_KIND), (name, REPLAY_KIND)))
            task.covers.update(statuses=statuses)
            if any(statuses[key] != expected for key, expected in ANCHOR_EXPECTED.items()):
                raise Refused("Anchor controls failed: the anchored replay is not meaningful")
            task.verdict = {"covered": "sat", "unreachable": "unsat"}[statuses[name]]
            task.reason = "anchored_connected_replay"
        except (Refused, ValueError, KeyError) as error:
            task.verdict, task.reason = "unknown", f"evidence_refused: {error}"
        return task

    def provider(self, contract):
        return self.provider_proof(contract_name(contract["text"]), contract["text"])

    def provider_proof(self, name, text, helpers=(), purpose="provider_contract"):
        """One provider-wrapper proof: a C (optionally under proved provider H) or an H alone."""
        result, script = self.call(purpose, PROVIDER, provider_body(name, text, helpers))
        return self.evaluate_provider(result, script, name, len(helpers), purpose)

    def check_provider_events(self, events, name, assumed=0, covers=()):
        """The provider wrapper's inventory and the same instance as the cut boundary.

        `name=None` is the blocking gate's context: no assertion, only its covers."""
        self.clock(PROVIDER, check_context(events, "provider", asserts=() if name is None else (name,),
                                           assumes=provider_names(assumed), covers=covers))
        metadata = check_instance(events, CUT_INSTANCE, ("clk", "en", "rst"), ("ph",))
        boundary = self.state["boundary"] or {}
        if metadata != {"module": boundary.get("module"), "parameters": boundary.get("parameters")}:
            raise Refused("Provider module or parameters differ from the cut instance")
        check_signal(events, "ph", 2, contains=(f"{CUT_INSTANCE}.ph",))
        check_signal(events, f"{CUT_INSTANCE}.ph", 2, port_type="output")
        check_signal(events, f"{CUT_INSTANCE}.en", 1, contains=("en",), port_type="input")

    def evaluate_provider(self, result, script, name, assumed=0, purpose="provider_contract"):
        task = self.task(purpose, PROVIDER, name, PROVIDER_KIND, result, script)
        try:
            self.check_provider_events(result["events"], name, assumed)
        except (Refused, ValueError, KeyError) as error:
            task.verdict, task.reason = "pending", f"evidence_refused: {error}"
            return task
        if task.verdict == "refuted":
            try:
                # Feedback only: the refutation is the native verdict above.
                task.trace = self.bind_trace(task, result, "provider-cex", PROVIDER, PROVIDER_TRACE)
            except (Refused, ValueError, OSError, KeyError) as error:
                task.trace = {"unreadable": str(error)}
        return task

    # resume/import boundary ------------------------------------------------
    # Persisted claims are pointers, not evidence. Before a resumed C or a certified
    # H is assumed anywhere, each claim is re-rendered with the same renderers and
    # its run is re-read from the runner's own result file through the same
    # evaluator. Nothing is re-proved, so modular attribution is unchanged.
    def linked(self, link, purpose, top, body, setup=True):
        """Reload one persisted run bound to the exact re-rendered query bytes."""
        try:
            script = Path(link["script"])
            if (link.get("purpose") != purpose or link.get("top") != top
                    or script.parent != self.job / "calls" or not script.name.endswith(f"-{purpose}.tcl")):
                raise Refused(f"Link does not name a {purpose} script of this job")
            data = script.read_bytes()
            if data != render_script(self.job, top, body, self.state["settings"]["time_limit"], setup):
                raise Refused(f"Persisted {purpose} claim differs from the query bytes actually run")
            rows = [row for row in self.calls() if row.get("script") == str(script)]
            if (len(rows) != 1 or rows[0].get("script_sha256") != digest(data)
                    or rows[0].get("run_id") != link["run_id"] or rows[0].get("run_dir") != link["run_dir"]
                    or rows[0].get("outcome") != "completed" or rows[0].get("artifact_errors")
                    or rows[0].get("sources_changed") is not False):
                raise Refused(f"Call record does not link the {purpose} script to this clean run")
            result = json.loads((Path(link["run_dir"]) / "result.json").read_bytes())
            if result.get("run_id") != link["run_id"] or result.get("run_dir") != link["run_dir"]:
                raise Refused(f"Runner result of {purpose} belongs to another run")
        except (OSError, ValueError, KeyError, TypeError) as error:
            raise Refused(f"Linked native evidence refused: {error}") from error
        return attest(result, script, digest(data), self.state), script

    def revalidate_target(self):
        target = validated_target(self.state["target"])
        link = self.state.get("target_link") or {}
        if self.state["mode"] == "core":
            self.linked(link, "abstract_consumer", HOST, consumer_body(target, []))
        else:
            self.linked(link, link.get("purpose"), TOP, full_body(target, []))
        return target

    def revalidate_cut_control(self):
        link = self.state.get("cut_control") or {}
        result, script = self.linked(link, "cut_control", HOST, cut_control_body())
        task = self.evaluate_cut_control(result, script)
        if task.verdict != "validated" or task.run_id != link["run_id"]:
            raise Refused(f"Cut control does not rederive: {task.reason}")

    def revalidate_contract(self, contract):
        """One accepted C: its admitted response bytes, renderings and closed provider proof.

        A C certified under provider-private H is re-read from its provider-helper job:
        each H alone and the C retry under exactly them (context-free provider evidence).
        """
        if contract.get("provider_helper_job"):
            name = self.contract_binding(contract, "certified")
            parked = contract.get("parked") or {}
            if any(parked.get(key) != contract.get(key) for key in PARKED_IDENTITY):
                raise Refused(f"The parked snapshot of {contract['id']} is another C")
            # Route from immutable inputs: the original parked run is natively pending,
            # and the provider chain derives from that snapshot, not from the core's phase.
            self.revalidate_pending_contract(parked)
            job = Pilot(contract["provider_helper_job"])
            job.load()
            job.revalidate_provider_route(self.job, parked)
            task = job.revalidate_provider_closure()
            route = {"sst_role": job.state["sst_role"], "sst_run": job.state["sst_link"]["run_id"],
                     "parked_run": parked["provider_run_id"], "round": job.state["round"]}
            if (task.link() != contract["provider"] or contract.get("provider_route") != route
                    or job.state["provider_closure"] != contract["provider_helpers"]
                    or (task.run_id, task.target) != (contract["provider_run_id"], name)
                    or contract.get("progress") != contract_progress(parked)):
                raise Refused(f"Provider-helper proof or route of {contract['id']} differs from its record")
            return
        self.contract_proof(contract, "certified", "proved")
        if contract.get("progress") != contract_progress(contract):
            raise Refused(f"The progress record of {contract['id']} differs from its gate")

    def revalidate_pending_contract(self, contract):
        """The parked C: same binding, and its provider run still re-reads as natively pending."""
        task = self.contract_proof(contract, "pending_in_provider", "pending")
        if not task.reason.startswith("native:"):
            raise Refused("The parked C is pending only through refused evidence")
        return task

    def contract_proof(self, contract, status, verdict):
        name = self.contract_binding(contract, status)
        self.revalidate_contract_gate(contract)
        result, script = self.linked(contract["provider"], "provider_contract", PROVIDER,
                                     provider_body(name, contract["text"]))
        task = self.evaluate_provider(result, script, name)
        if task.verdict != verdict or task.run_id != contract["provider_run_id"]:
            raise Refused(f"Provider run of {contract['id']} does not rederive as {verdict}: {task.reason}")
        return task

    def contract_binding(self, contract, status):
        """A C's admitted response bytes and renderings; returns its provider target name."""
        try:
            text = contract["text"]
            request = self.job / "requests" / f"round-{contract['round']:02d}.json"
            response = self.job / "responses" / f"round-{contract['round']:02d}.json"
            request_bytes, response_bytes = request.read_bytes(), response.read_bytes()
            if (digest(request_bytes) != contract["request_sha256"]
                    or digest(response_bytes) != contract["response_sha256"]
                    or contract["response_copy"] != str(response)):
                raise Refused("Accepted C is not bound to its request/response bytes")
            candidates = generation.validate_response(
                GenerationRequest(request_bytes, 1, CONTRACT_CANDIDATES), response_bytes)["candidates"]
            if len(candidates) != 1 or (candidates[0].id, candidates[0].expression) != (contract["id"], text):
                raise Refused("Accepted C differs from the admitted response")
            name = contract_name(text)
            if (contract.get("status") != status
                    or contract["host_text"] != admit(text, CONTRACT_VOCABULARY).render(CONTRACT_TO_HOST)
                    or (contract["provider_target"], contract["provider_kind"]) != (name, PROVIDER_KIND)):
                raise Refused("C rendering, status or provider identity is stale")
        except (KeyError, TypeError, ValueError, OSError) as error:
            raise Refused(f"C refused: {error}") from error
        return name

    def revalidate_imports(self):
        """Before any C import: target, cut semantics and every accepted C rederive."""
        self.verify()
        target = self.revalidate_target()
        self.revalidate_cut_control()
        for contract in self.state["accepted"]:
            self.revalidate_contract(contract)
        return target

    def revalidate_route_predecessor(self, target):
        """A natural M2 core's direct-H predecessor still re-derives (experiment attribution)."""
        state = self.state
        recorded = state.get("direct_h")
        if (state.get("arm"), state.get("route")) == ("M2", "natural") and recorded is None:
            raise Refused("A natural M2 core carries no direct-H predecessor")
        if recorded is not None:
            if (state.get("arm"), state.get("route")) != ("M2", "natural"):
                raise Refused("Only a natural M2 core carries a direct-H predecessor")
            fresh = direct_h_predecessor(recorded["job"], target, state.get("h_binding"), state["settings"]["jobs"])
            if fresh != recorded:
                raise Refused("The direct-H predecessor changed")

    def revalidate_final(self, certificate):
        """The certified final run, re-read through its own renderer and evaluator."""
        state = self.state
        target = validated_target(state["target"])
        final = certificate.get("final_run") or {}
        purpose, mode = final.get("purpose"), state["mode"]
        deps = state.get("dependencies") or []
        if mode == "full" and purpose in ("b0_full", "direct_h_full", "p_under_certified_h"):
            if (certificate.get("contracts") or final != state.get("target_link")
                    or certificate.get("dependencies") != deps
                    or bool(deps) != (purpose == "p_under_certified_h")):
                raise Refused("Full-mode certificate carries contracts, other dependencies or another final run")
            # Re-derives every certified H dependency (and its binding) before the final run.
            task = self.revalidate_full_verdict()
        elif mode == "cti" and purpose == "abstract_consumer_local_h":
            closure = state.get("local_closure") or []
            if (not closure or certificate.get("local_helpers") != closure
                    or certificate.get("contracts") != state["accepted"] or certificate.get("dependencies")
                    or certificate.get("cut_control") != state.get("cut_control")
                    or final != state.get("retry_link")):
                raise Refused("Certificate local closure, C, cut control or final run differ from the job")
            self.revalidate_cti()
            self.revalidate_cut_inputs()
            self.revalidate_locals(state["local_proved"])
            task = self.revalidate_retry()
        elif purpose in ("abstract_consumer", "abstract_consumer_conditional") and mode == "core":
            contracts = state["accepted"]
            if (certificate.get("contracts") != contracts or certificate.get("dependencies")
                    or certificate.get("cut_control") != state.get("cut_control")
                    or (purpose == "abstract_consumer_conditional") != bool(contracts)):
                raise Refused("Certificate contracts or cut control differ from the job's linked claims")
            self.revalidate_route_predecessor(target)
            self.revalidate_imports()
            result, script = self.linked(final, purpose, HOST, consumer_body(target, contracts))
            task = self.evaluate_consumer(result, script, target, len(contracts))
        else:
            raise Refused("Certificate names no supported final run")
        if (task.verdict, task.run_id, task.target) != ("proved", final.get("run_id"), final.get("target")):
            raise Refused(f"Certified final run does not rederive as proved: {task.reason}")
        return target

    # SST / CTI ------------------------------------------------------------
    def evaluate_sst(self, result, script, native, assumed, local=0):
        """Gate one SST step query: a CTI is only the single SST-tagged trace of this target.

        An initialized counterexample, an untagged trace or an unflagged query is never a
        CTI. No trace at all is `no_cti`; anything unclean or inconsistent is `error`.
        """
        context = self.state["context"]
        top = {"full": TOP, "cut": HOST, "provider": PROVIDER}[context]
        task = Task("sst_cti", top, native, SST_KIND, result.get("run_id", ""), result.get("run_dir", ""),
                    "error", "", script=str(script))
        try:
            if not helper_flow.clean_result(result):
                raise Refused("SST run is not clean")
            events = result["events"]
            if context == "full":
                self.clock(TOP, check_context(events, "full", asserts=original_asserts(TOP),
                                              assumes=supports(assumed)))
            elif context == "provider":
                self.check_provider_events(events, native, assumed)
            else:
                task.boundary = check_host(events)
                self.clock(HOST, check_cut(events, original_asserts(HOST),
                                           supports(assumed) + local_names(local)))
                self.pin_boundary(task.boundary)
            record = _one(events, "property", property=native, query_kind=SST_KIND)
            if record.get("helper") != "0" or record.get("raw_reason") in SST_ERROR_REASONS:
                raise Refused("SST query is a helper or failed natively")
            task.covers = {key: record.get(field) for key, field in
                           (("status", "status"), ("reason", "raw_reason"), ("sst", "sst"))}
            traces = helper_flow.events_of(result, "trace")
            if not traces:
                task.verdict, task.reason = "no_cti", f"no SST-tagged trace ({task.covers})"
                return task
            trace = traces[0]
            if (len(traces) != 1 or trace.get("tag") != "SST" or trace.get("waveform") != "cti.vcd"
                    or record.get("sst") != "1" or not trace.get("trace_id")
                    or trace["trace_id"] not in str(record.get("trace_id", "")).split()):
                raise Refused("The exported trace is not the single SST-tagged trace of this target")
            raw = (Path(task.run_dir) / "cti.vcd").read_bytes()
            if not raw or len(raw) > helper_flow.MAX_TRACE_BYTES:
                raise Refused("Missing or oversized SST waveform")
            helper_flow.declared_trace_paths(raw.decode("utf-8"))
            copy = self.job / "traces" / f"{Path(task.run_dir).name}-cti.vcd"
            copy.parent.mkdir(exist_ok=True)
            copy.write_bytes(raw)
            task.trace = {"run_waveform": str(Path(task.run_dir) / "cti.vcd"), "copy": str(copy),
                          "sha256": digest(raw), "trace_id": trace["trace_id"], "tag": "SST"}
            # The same SST trace with its projection signals: the gate's witness source.
            export = _one(events, "hier_sst_signals", trace_id=trace["trace_id"])
            length = int(export.get("length", ""))
            raw = (Path(task.run_dir) / "cti-signals.vcd").read_bytes()
            if export.get("waveform") != "cti-signals.vcd" or not raw or len(raw) > MAX_TRACE_BYTES \
                    or length < 2:
                raise Refused("The SST projection export is missing, oversized or shorter than two frames")
            read_trace(raw.decode("utf-8"), top, SST_SIGNALS[context], length)
            signals = self.job / "traces" / f"{Path(task.run_dir).name}-cti-signals.vcd"
            signals.write_bytes(raw)
            task.trace["signals"] = {"copy": str(signals), "sha256": digest(raw), "length": length}
            task.verdict, task.reason = "cti", "sst_tagged_trace"
        except (Refused, ValueError, OSError, KeyError) as error:
            task.verdict, task.reason = "error", f"evidence_refused: {error}"
        return task

    def sst_spec(self, target):
        """(top, body, native target, assumed count, local count) of this job's SST query."""
        state = self.state
        if state["context"] == "full":
            bodies = [h["target"]["body"] for h in state["sst_assumed_h"]]
            return TOP, full_sst_body(target, bodies), target.native(TOP), len(bodies), 0
        if state["context"] == "provider":
            contract, prior = state["contract"], state["prior_provider"]
            return (PROVIDER, provider_sst_body(contract["name"], contract["text"], prior), contract["name"],
                    len(prior), 0)
        return (HOST, cut_sst_body(target, state["accepted"], state["prior_local"]), target.native(HOST),
                len(state["accepted"]), len(state["prior_local"]))

    def revalidate_cti(self, route=True):
        """The SST CTI and the helper request this job issued, re-read from its own files.

        With `route`, the label, round and assumed set are also re-derived from the
        predecessor's present state. That is only meaningful while the predecessor still
        stands where it did (before a handoff); afterwards the route stays attested by the
        handoff record and only the context-free evidence is re-read (`route=False`).
        """
        self.verify()
        state = self.state
        target = validated_target(state["target"])
        if route:
            spec = sst_predecessor(state["after"]["job"], state["after"].get("contract_id"))
            if asdict(spec["target"]) != state["target"] or any(
                    spec[key] != state.get(key) for key in
                    ("arm", "after", "context", "accepted", "prior_local", "sst_assumed_h", "round", "sst_role",
                     "contract", "prior_provider")):
                raise Refused("The SST predecessor, route label or assumed set changed")
        top, body, native, assumed, local = self.sst_spec(target)
        result, script = self.linked(state["sst_link"], "sst_cti", top, body)
        task = self.evaluate_sst(result, script, native, assumed, local)
        if (task.verdict != "cti" or task.run_id != state["sst_link"]["run_id"]
                or task.trace != state["cti"]):
            raise Refused(f"SST CTI does not rederive: {task.reason}")
        request = state["helper_request"]
        if sha_file(request["path"]) != request["sha256"]:
            raise Refused("The helper request bytes changed")
        return target

    def admitted_helpers(self):
        """Re-admit this job's helper response from its bytes; the persisted list is not trusted."""
        state = self.state
        response = state["helper_response"]
        raw = Path(response["copy"]).read_bytes()
        payload = Path(state["helper_request"]["path"]).read_bytes()
        if digest(raw) != response["response_sha256"] or digest(payload) != response["request_sha256"]:
            raise Refused("Helper request/response bytes changed")
        parsed = generation.validate_response(
            GenerationRequest(payload, MAX_HELPERS, generation.HELPER_CANDIDATES), raw)["candidates"]
        admitted = []
        for record in state["candidates"]:
            if record["status"] != "admitted":
                continue
            matches = [c for c in parsed if c.id == record["id"]]
            if len(matches) != 1 or matches[0].expression != record["text"]:
                raise Refused(f"Admitted helper {record['id']} differs from the response bytes")
            admit_helper(matches[0], helper_vocabulary(state))
            admitted.append(record)
        return admitted

    def revalidate_full_verdict(self):
        """A full job's final P verdict and its certified H, for an SST after it."""
        state = self.state
        target = validated_target(state["target"])
        bodies = []
        for dep in state.get("dependencies") or []:
            helper, record = certified_helper(dep["job"], state["arm"])
            if record != dep:
                raise Refused("A certified H dependency changed")
            bodies.append(helper.body)
        link = state.get("target_link") or {}
        result, script = self.linked(link, link.get("purpose"), TOP, full_body(target, bodies))
        return self.evaluate_full(result, script, target, len(bodies), link["purpose"])

    def revalidate_core_verdict(self):
        """A core job's last abstract-consumer verdict under its certified C."""
        target = self.revalidate_imports()
        contracts = self.state["accepted"]
        last = [h["task"] for h in self.state["history"] if h.get("step") == "abstract_consumer"][-1]
        link = {key: last[key] for key in ("script", "run_dir", "run_id", "purpose", "top", "target", "kind")}
        result, script = self.linked(link, last["purpose"], HOST, consumer_body(target, contracts))
        return self.evaluate_consumer(result, script, target, len(contracts))

    def revalidate_locals(self, records):
        """Each consumer-local H: gate-blocked, then proved alone in this cut under exactly the C."""
        eligible = {r["id"]: r["text"] for r in self.eligible_helpers()} if records else {}
        for record in records:
            if eligible.get(record["id"]) != record["text"]:
                raise Refused(f"Local helper {record['name']} was not individually gate-blocked")
            helper = local_target(record["text"], record["origin"])
            if (helper.name, helper.expression.render(HOST_NAMES)) != (record["name"], record["host_text"]):
                raise Refused("Local helper identity or rendering is stale")
            result, script = self.linked(record["link"], "local_helper", HOST,
                                         consumer_body(helper, self.state["accepted"]))
            task = self.evaluate_consumer(result, script, helper, len(self.state["accepted"]),
                                          purpose="local_helper")
            if task.verdict != "proved" or task.run_id != record["link"]["run_id"]:
                raise Refused(f"Local helper {record['name']} does not rederive as proved")

    def revalidate_retry(self):
        """This job's Q retry under certified C plus its local-H closure."""
        target = validated_target(self.state["target"])
        closure = self.state["local_closure"]
        if closure != self.state["prior_local"] + self.state["local_proved"]:
            raise Refused("The local-H closure differs from its proved members")
        result, script = self.linked(self.state["retry_link"], "abstract_consumer_local_h", HOST,
                                     consumer_body(target, self.state["accepted"], closure))
        return self.evaluate_consumer(result, script, target, len(self.state["accepted"]), len(closure),
                                      purpose="abstract_consumer_local_h")

    def revalidate_cut_inputs(self):
        """The certified C (from the core job) and any prior-round local H still rederive."""
        after = self.state["after"]
        core = Pilot(after["core_job"])
        core.load()
        core.revalidate_imports()
        if core.state["accepted"] != self.state["accepted"] or core.state["boundary"] != self.state["boundary"]:
            raise Refused("The core job's certified C or cut boundary changed")
        if self.state["prior_local"]:
            previous = Pilot(after["job"])
            previous.load()
            previous.revalidate_cti()
            previous.revalidate_cut_inputs()
            previous.revalidate_locals(previous.state["local_proved"])
            # Prior local proofs live in, and were re-read by, the previous cut job.
            if previous.state["prior_local"] + previous.state["local_proved"] != self.state["prior_local"]:
                raise Refused("Prior-round local helpers changed")

    def revalidate_provider_helpers(self, records):
        """Each provider-private H: gate-blocked, then proved alone in the provider, assuming nothing."""
        eligible = {r["id"]: r["text"] for r in self.eligible_helpers()} if records else {}
        for record in records:
            if eligible.get(record["id"]) != record["text"]:
                raise Refused(f"Provider helper {record['name']} was not individually gate-blocked")
            helper = provider_target(record["text"], record["origin"])
            if helper.name != record["name"]:
                raise Refused("Provider helper identity is stale")
            result, script = self.linked(record["link"], "provider_helper", PROVIDER,
                                         provider_body(helper.name, helper.body))
            task = self.evaluate_provider(result, script, helper.name, purpose="provider_helper")
            if task.verdict != "proved" or task.run_id != record["link"]["run_id"]:
                raise Refused(f"Provider helper {record['name']} does not rederive as proved")

    def revalidate_provider_retry(self):
        """The C retry under exactly this job's provider-H closure."""
        state, contract = self.state, self.state["contract"]
        closure = state["provider_closure"]
        if closure != state["prior_provider"] + state["provider_proved"]:
            raise Refused("The provider-H closure differs from its proved members")
        result, script = self.linked(state["provider_retry_link"], "provider_contract_under_h", PROVIDER,
                                     provider_body(contract["name"], contract["text"], closure))
        return self.evaluate_provider(result, script, contract["name"], len(closure),
                                      purpose="provider_contract_under_h")

    def revalidate_provider_route(self, core_path, parked, outcome="provider_c_proved_under_h"):
        """This provider job's natural route, re-derived from the ORIGINAL parked C only.

        Never from the core's present phase: the parked run itself must re-read as natively
        pending (checked by the caller), this job must be the natural, non-diagnostic job of
        exactly that C, and a round-2 job's predecessor must be the round-1 job of the same
        C whose own retry re-reads as natively pending under its independently proved H.
        """
        state = self.state
        expected = {"id": parked["id"], "text": parked["text"], "name": contract_name(parked["text"])}
        if ((state.get("mode"), state.get("context"), state.get("arm")) != ("cti", "provider", "M1")
                or state["after"].get("core_job") != str(core_path) or state["after"].get("contract_id") is not None
                or state.get("contract") != expected or state.get("sst_role") != NATURAL_ROLE
                or state.get("outcome") != outcome):
            raise Refused("The provider job is not the natural helper job of this parked C")
        self.revalidate_cti(route=False)
        if state["round"] == 1:
            if (state["after"]["job"], state["after"]["mode"], state["prior_provider"]) != (str(core_path), "core", []):
                raise Refused("A round-1 provider job must follow the core's parked C directly")
            return
        if state["round"] != 2:
            raise Refused(f"At most {MAX_HELPER_ROUNDS} provider helper rounds")
        previous = Pilot(state["after"]["job"])
        previous.load()
        previous.revalidate_provider_route(core_path, parked, "provider_c_pending_under_h")
        if previous.state["round"] != 1:
            raise Refused("A round-2 provider job must follow the round-1 job")
        previous.revalidate_provider_helpers(previous.state["provider_proved"])
        task = previous.revalidate_provider_retry()
        if task.verdict != "pending" or not task.reason.startswith("native:"):
            raise Refused("The round-1 retry does not re-read as natively pending")
        if state["prior_provider"] != previous.state["prior_provider"] + previous.state["provider_proved"]:
            raise Refused("Prior-round provider helpers changed")

    def revalidate_provider_closure(self):
        """Context-free provider evidence for C under provider H; the route was attested at handoff."""
        state = self.state
        if (state.get("mode"), state.get("context"), state.get("outcome")) != (
                "cti", "provider", "provider_c_proved_under_h"):
            raise Refused("Not a provider-helper job whose C retry proved")
        self.revalidate_cti(route=False)
        eligible = {record["id"]: record["text"] for record in self.eligible_helpers()}
        if any(eligible.get(record["id"]) != record["text"] for record in state["provider_proved"]):
            raise Refused("A proved provider H is not an admitted, gate-blocked candidate of this job")
        self.revalidate_provider_helpers(state["provider_proved"])
        if state["prior_provider"]:
            previous = Pilot(state["after"]["job"])
            previous.load()
            previous.revalidate_provider_helpers(previous.state["provider_proved"])
            if previous.state["prior_provider"] + previous.state["provider_proved"] != state["prior_provider"]:
                raise Refused("Prior-round provider helpers changed")
        task = self.revalidate_provider_retry()
        if task.verdict != "proved" or task.run_id != state["provider_retry_link"]["run_id"]:
            raise Refused(f"The C retry under provider H does not rederive as proved: {task.reason}")
        return task

    # pre-proof blocking gate ----------------------------------------------
    # A spec is rebuilt from immutable inputs only (hashed trace bytes, admitted
    # candidate text, the witness job's own supports), so the same spec drives the live
    # call and its read-only revalidation; stored verdicts are never trusted.
    def evaluate_gate(self, result, script, spec):
        problems = []
        try:
            if not helper_flow.clean_result(result):
                raise Refused("Gate run is not clean")
            spec["check"](result["events"])
        except (Refused, ValueError, KeyError) as error:
            problems.append(str(error))
        results = blocking.classify(result.get("events") or [], spec["plan"], kind=GATE_KIND)
        if problems:
            # A context that cannot be audited licenses no blocked/not_blocked claim.
            base = blocking.baseline_of(spec["plan"])
            for name, row in results.items():
                if name != base:
                    row["verdict"] = "inconclusive_context"
        record = blocking.gate_record(spec["witness"], spec["plan"], results,
                                      context_sha256=spec["context_sha256"],
                                      context_pins=dict(SOURCE_PINS, **{EMPTY_INIT: digest(b"")}), kind=GATE_KIND)
        task = Task("blocking_gate", spec["top"], blocking.baseline_of(spec["plan"]), GATE_KIND,
                    result.get("run_id", ""), result.get("run_dir", ""), "gated", "", script=str(script))
        return {"link": task.link(), "record": record, "context_problems": problems,
                "verdicts": {c[0].name: results[q]["verdict"] for q, c in spec["plan"].items() if len(c) == 1},
                "joint": next((results[q]["verdict"] for q, c in spec["plan"].items() if len(c) > 1), None)}

    def gate_call(self, spec):
        if not (self.job / EMPTY_INIT).exists():
            (self.job / EMPTY_INIT).write_bytes(b"")
        result, script = self.call("blocking_gate", spec["top"], spec["body"], spec["setup"])
        return self.evaluate_gate(result, script, spec)

    def gate_reread(self, spec, stored):
        """Recompute a stored gate from its rendered script and the runner's own result."""
        if (self.job / EMPTY_INIT).read_bytes() != b"":
            raise Refused("The empty initial-state file changed")
        result, script = self.linked(stored["link"], "blocking_gate", spec["top"], spec["body"], spec["setup"])
        fresh = self.evaluate_gate(result, script, spec)
        if any(fresh[key] != stored.get(key) for key in ("record", "context_problems", "verdicts", "joint")):
            raise Refused("The stored blocking gate does not re-derive from its native evidence")
        return fresh

    def check_witness_origin(self, witness_rec, prior, target):
        """The driving CEX re-derives from its retained native run, never from a copied hash.

        A core witness re-reads its own cut run in this job (same supports, still an
        initialized CEX with these trace bytes). A witness returned from a local retry is
        bound by the core's own handoff attestation of that local job and run.
        """
        copy = Path(witness_rec["trace_copy"])
        if witness_rec.get("witness_source") == "consumer_local_retry_cex":
            rows = [r for r in self.state.get("local_returns", [])
                    if r["retry_link"]["run_id"] == witness_rec["run_id"]]
            if (len(rows) != 1 or rows[0]["trace_sha256"] != witness_rec["trace_sha256"]
                    or copy.parent != Path(rows[0]["local_job"]) / "traces"):
                raise Refused("The returned witness is not this core's attested local retry CEX")
            return
        link = witness_rec.get("link") or {}
        if copy.parent != self.job / "traces":
            raise Refused("The witness trace is not this job's own trace")
        result, script = self.linked(link, link.get("purpose"), HOST, consumer_body(target, prior))
        task = self.evaluate_consumer(result, script, target, len(prior))
        if (task.verdict != "refuted" or task.run_id != witness_rec["run_id"]
                or (task.trace or {}).get("sha256") != witness_rec["trace_sha256"]
                or task.trace.get("copy") != str(copy)):
            raise Refused("The witness does not re-derive from its retained cut run")

    def contract_gate_spec(self, contract, witness_rec, prior):
        """C against the current abstract CEX: same initialized cut, anchors and supports."""
        target = validated_target(self.state["target"])
        self.check_witness_origin(witness_rec, prior, target)
        raw = Path(witness_rec["trace_copy"]).read_bytes()
        if digest(raw) != witness_rec["trace_sha256"]:
            raise Refused("The witness trace bytes changed")
        samples = read_trace(raw.decode("utf-8"), HOST, HOST_TRACE, witness_rec["length"])
        check_cut_samples(samples, target)
        widths = {"en": 1, f"{DUT}.pb": 2}   # the cut's free inputs: they fix the cut trace
        frames = tuple({path: gate_bits(s[path], w) for path, w in widths.items()} for s in samples)
        anchors = tuple("!rst && first_sample" if i == 0 else "!rst && !first_sample" for i in range(len(samples)))
        witness = blocking.Witness(
            "initialized_cex", tuple(blocking.Signal(p, w) for p, w in widths.items()), frames, anchors,
            target.violation(HOST_NAMES), source={k: v for k, v in witness_rec.items() if k != "trace_copy"})
        plan = blocking.queries("C", [blocking.Candidate("C0", "contract", contract["host_text"])], joint=False)
        seconds = max(1, int(self.state["settings"]["time_limit"]))
        covers, proves, cover_names = split_cover_lines(witness, plan, seconds, ((GATE_RST, "rst"),))
        assumes, names = cut_assumptions(prior)
        context_lines = host_probe() + assumes
        body = context_lines + covers + inventory(original_asserts(HOST), names, cover_names) + \
            [f"hier_cut {HOST_CUT}"] + proves

        def check(events):
            if check_host(events) != self.state["boundary"]:
                raise Refused("Gate host differs from the cut boundary")
            self.clock(HOST, check_cut(events, original_asserts(HOST), names, cover_names))
            if cover_statuses(events, ((GATE_RST, GATE_KIND),))[GATE_RST] != "unreachable":
                raise Refused("rst is not held low: the anchored witness is not meaningful")
        return {"top": HOST, "body": body, "setup": True, "witness": witness, "plan": plan, "check": check,
                "context_sha256": digest("\n".join(context_lines + [f"hier_cut {HOST_CUT}"]).encode())}

    def contract_gate(self, contract):
        """One gate call for the proposed C against the current witness (before any proof)."""
        state = self.state
        witness, accepted = state["witness"], state["accepted"]
        cut = witness["cut"]
        witness_rec = {"trace_copy": cut["trace"]["copy"], "trace_sha256": cut["trace"]["sha256"],
                       "length": cut["trace"]["length"], "run_id": cut["run_id"], "purpose": cut["purpose"],
                       "witness_source": witness.get("source", "core_cut"),
                       "accepted_ids": witness.get("accepted_ids"),
                       "link": {key: cut[key] for key in ("script", "run_dir", "run_id", "purpose", "top",
                                                          "target", "kind")}}
        if witness_rec["accepted_ids"] != [c["id"] for c in accepted]:
            raise Refused("The certified supports differ from the witness job's supports")
        stored = self.gate_call(self.contract_gate_spec(contract, witness_rec, accepted))
        return dict(stored, witness=witness_rec, verdict=stored["verdicts"]["C0"])

    def revalidate_contract_gate(self, contract):
        """A C's pre-proof gate, recomputed in exactly the supports its witness job had."""
        stored = contract.get("gate") or {}
        ids = (stored.get("witness") or {}).get("accepted_ids")
        prior = self.state["accepted"][:len(ids or [])]
        if ids is None or [c["id"] for c in prior] != ids:
            raise Refused(f"{contract['id']} carries no gate in its witness job's supports")
        fresh = self.gate_reread(self.contract_gate_spec(contract, stored["witness"], prior), stored)
        if fresh["verdicts"]["C0"] != "blocked" or stored.get("verdict") != "blocked":
            raise Refused(f"{contract['id']} was not individually blocked before its proof")
        return fresh

    def helper_gate_spec(self, records):
        """H against its SST CTI: uninitialized, same transition relation and assumptions,
        the target hypothesis on the induction prefix only, no reset reachability."""
        state, context = self.state, self.state["context"]
        target = validated_target(state["target"])
        top = {"full": TOP, "cut": HOST, "provider": PROVIDER}[context]
        export = state["cti"]["signals"]
        if Path(export["copy"]).parent != self.job / "traces":
            raise Refused("The SST projection is not this job's own trace")
        raw = Path(export["copy"]).read_bytes()
        if digest(raw) != export["sha256"]:
            raise Refused("The SST projection bytes changed")
        # Raw MSB-first bits: the known bits of a partially unknown vector stay pinned;
        # unknown bits stay existential (never zero-filled).
        samples = read_trace(raw.decode("utf-8"), top, SST_SIGNALS[context], export["length"], raw=True)
        widths = {path: width for path, width in SST_SIGNALS[context].items() if path != "clk"}
        frames = tuple({path: s[path] for path in widths} for s in samples)
        if context == "full":
            hypothesis, endpoint = target.body, target.violation()
            texts = [r["text"] for r in records]
            bodies = [h["target"]["body"] for h in state["sst_assumed_h"]]
            names = supports(len(bodies))
            context_lines = ["hier_require_uncut", *(f"assume -name {n} {{{t}}}" for n, t in zip(names, bodies))]
            asserts, tail = original_asserts(TOP), ["hier_context full"]
        elif context == "cut":
            hypothesis, endpoint = target.expression.render(HOST_NAMES), target.violation(HOST_NAMES)
            texts = [admit(r["text"], TOP_VOCABULARY, relational=True).render(HOST_NAMES) for r in records]
            assumes, names = cut_assumptions(state["accepted"], state["prior_local"])
            context_lines = host_probe() + assumes
            asserts, tail = original_asserts(HOST), [f"hier_cut {HOST_CUT}"]
        else:
            hypothesis, endpoint = state["contract"]["text"], f"!({state['contract']['text']})"
            texts = [r["text"] for r in records]
            prior = state["prior_provider"]
            names = provider_names(len(prior))
            context_lines = ["hier_require_uncut", f"hier_instance {CUT_INSTANCE}",
                             *(f"hier_signal {n}" for n in ("ph", f"{CUT_INSTANCE}.ph", f"{CUT_INSTANCE}.en")),
                             *(f"assume -name {n} {{{h['text']}}}" for n, h in zip(names, prior))]
            asserts, tail = [], ["hier_context provider"]
        witness = blocking.Witness(
            "uninitialized_cti", tuple(blocking.Signal(p, w) for p, w in widths.items()), frames,
            ("",) * len(frames), endpoint, hypothesis=hypothesis, prefix_frames=SST_PREFIX_FRAMES,
            source={"kind": "sst_cti", "context": context, "target": target.name,
                    "sst_run_id": state["sst_link"]["run_id"], "trace_id": state["cti"]["trace_id"],
                    "trace_sha256": state["cti"]["sha256"], "signals_sha256": export["sha256"],
                    "sst_assumed": [*(h["target"]["body"] for h in state["sst_assumed_h"]),
                                    *(c["text"] for c in state["accepted"]),
                                    *(h["text"] for h in state["prior_local"] + state["prior_provider"])]})
        candidates = [blocking.Candidate(f"H{i}", "helper", text) for i, text in enumerate(texts)]
        plan = blocking.queries("H", candidates, joint=len(candidates) > 1)
        seconds = max(1, int(state["settings"]["time_limit"]))
        covers, proves, cover_names = split_cover_lines(witness, plan, seconds)
        setup = uninitialized_setup(self.job, top)
        # The initial-state readback precedes the cut: it lists the elaborated design's
        # state bits, which the source fixes (see GATE_STATE_BITS).
        body = setup + context_lines + covers + inventory(asserts, names, cover_names) + init_readback() + \
            tail + proves

        def check(events):
            # The native clock readback is audited like every other run of this job.
            if context == "full":
                self.clock(TOP, check_context(events, "full", asserts=asserts, assumes=names, covers=cover_names))
            elif context == "cut":
                if check_host(events) != state["boundary"]:
                    raise Refused("Gate host differs from the cut boundary")
                self.clock(HOST, check_cut(events, asserts, names, cover_names))
            else:
                self.check_provider_events(events, None, len(names), cover_names)
            problems = init_problems(events, top)
            if problems:
                raise Refused(problems[0])
        return {"top": top, "body": body, "setup": False, "witness": witness, "plan": plan, "check": check,
                "context_sha256": digest("\n".join(setup + context_lines + tail).encode())}

    def eligible_helpers(self):
        """Admitted helpers whose recomputed gate verdict is individually `blocked`."""
        stored = self.state.get("helper_gate")
        if not stored:
            raise Refused("This helper job carries no blocking gate")
        # The CTI and its projection re-derive from the retained SST run first.
        self.revalidate_cti(route=False)
        admitted = self.admitted_helpers()
        fresh = self.gate_reread(self.helper_gate_spec(admitted), stored)
        return [r for i, r in enumerate(admitted) if fresh["verdicts"].get(f"H{i}") == "blocked"]

    # the contract-proof core ---------------------------------------------
    def after_cut(self, task):
        """Route one abstract-consumer result through replay to a request or an end."""
        self.transition("abstract_consumer", task=asdict(task))
        if task.verdict == "proved":
            outcome = ("q_proved_under_certified_contracts" if self.state["accepted"]
                       else "q_proved_cut_unconditional")
            self.certify(task)
            return self.finish(outcome)
        if task.verdict != "refuted":
            return self.finish("unresolved_cut_pending", reason=task.reason)
        return self.replay_route(task)

    def replay_route(self, task, witness_extra=None):
        """The same anchored connected replay and C-request path for any initialized cut CEX."""
        target = self.target
        replay = self.replay(target, task.trace["samples"])
        self.transition("connected_replay", task=asdict(replay))
        if replay.verdict == "sat":
            outcome = ("original_target_refuted" if target.kind == "original"
                       else "helper_refuted_p_unaffected")
            return self.finish(outcome, evidence={"cut_run": task.run_id, "replay_run": replay.run_id})
        if replay.verdict != "unsat":
            return self.finish("unresolved_replay_unknown", reason=replay.reason)
        # The supports the witness was found under; a C gate must run in exactly these.
        self.state["witness"] = dict({"cut": asdict(task), "replay": asdict(replay),
                                      "accepted_ids": [c["id"] for c in self.state["accepted"]]},
                                     **(witness_extra or {}))
        return self.request()

    def request(self):
        settings = self.state["settings"]
        if self.state["round"] >= settings["max_rounds"]:
            return self.finish("unresolved_rounds_exhausted")
        self.state["round"] += 1
        package = build_request(self.state, self.job)
        path = self.job / "requests" / f"round-{self.state['round']:02d}.json"
        path.parent.mkdir(exist_ok=True)
        with path.open("xb") as stream:
            stream.write(package.payload)
        self.state.update(phase="awaiting_contract", pending={
            "round": self.state["round"], "path": str(path), "sha256": digest(package.payload)})
        self.transition("contract_requested", request=self.state["pending"])
        return "awaiting_contract"

    def resume(self, response_path, request_sha256, origin):
        pending = self.state.get("pending")
        if self.state["phase"] != "awaiting_contract" or not pending:
            raise Refused("This job is not awaiting a contract response")
        if request_sha256 != pending["sha256"] or sha_file(pending["path"]) != pending["sha256"]:
            raise Refused("The response does not answer this job's pending request bytes")
        if not isinstance(origin, str) or not origin.strip():
            raise Refused("A truthful --response-origin is required")
        # Nothing persisted is trusted on resume, before any native call or import.
        self.revalidate_imports()
        raw = Path(response_path).read_bytes()
        copy = self.job / "responses" / f"round-{pending['round']:02d}.json"
        copy.parent.mkdir(exist_ok=True)
        with copy.open("xb") as stream:
            stream.write(raw)
        binding = {"round": pending["round"], "request_sha256": pending["sha256"],
                   "response_sha256": digest(raw), "response_copy": str(copy), "origin": origin,
                   "source_class": source_class(origin)}
        self.state["pending"] = None
        self.state["phase"] = "running"
        request = GenerationRequest(Path(pending["path"]).read_bytes(), 1, CONTRACT_CANDIDATES)
        try:
            candidates = generation.validate_response(request, raw)["candidates"]
        except (ValueError, RecursionError) as error:
            return self.refine(dict(binding, status="inadmissible", reason=str(error)))
        if not candidates:
            return self.finish("unresolved_no_candidate", binding=binding)
        candidate = candidates[0]
        try:
            expression = admit(candidate.expression, CONTRACT_VOCABULARY)
            if set(candidate.signals) != set(expression.names):
                raise ValueError("Listed signals differ from the referenced interface names")
            if any(row.get("text") == candidate.expression
                   for row in self.state["accepted"] + self.state["rejected"]):
                raise ValueError("Candidate repeats an earlier contract")
        except ValueError as error:
            return self.refine(dict(binding, status="inadmissible", id=candidate.id,
                                    text=candidate.expression, reason=str(error)))
        contract = dict(binding, id=candidate.id, text=candidate.expression,
                        host_text=expression.render(CONTRACT_TO_HOST), rationale=candidate.rationale)
        # Pre-proof eligibility: C must individually exclude the driving abstract CEX in
        # the same initialized cut and supports. Unknown or not blocked is feedback only.
        check = self.contract_gate(contract)
        contract["gate"] = check
        self.transition("blocking_gate", verdict=check["verdict"], link=check["link"])
        if check["verdict"] != "blocked":
            status = "not_blocked_by_gate" if check["verdict"] == "not_blocked" else "gate_inconclusive"
            return self.refine(dict(contract, status=status))
        proof = self.provider(contract)
        self.transition("provider_contract", task=asdict(proof))
        if proof.verdict == "refuted":
            return self.refine(dict(contract, status="refuted_in_provider", provider=asdict(proof)))
        if (proof.verdict == "pending" and self.state.get("arm") == "M1"
                and proof.reason.startswith("native:")):
            # M1 only: a natively pending provider C may be helped by provider-private H.
            # BC (and any refused-evidence pending) keeps the ordinary refinement.
            parked = dict(contract, status="pending_in_provider", provider_run_id=proof.run_id,
                          provider_target=proof.target, provider_kind=proof.kind, provider=proof.link())
            self.state.update(provider_pending=parked, phase="provider_pending", outcome="provider_pending")
            self.transition("provider_pending", contract=parked)
            return "provider_pending"
        if proof.verdict != "proved":
            return self.refine(dict(contract, status="unproved_in_provider", provider=asdict(proof)))
        contract.update(status="certified", provider_run_id=proof.run_id, provider_target=proof.target,
                        provider_kind=proof.kind, provider=proof.link(), progress=contract_progress(contract))
        self.state["accepted"].append(contract)
        self.save()
        target = self.revalidate_imports()
        return self.after_cut(self.consumer(target, self.state["accepted"]))

    def refine(self, rejected):
        """A rejected or unproved C is never imported and never refutes the target."""
        self.state["rejected"].append(rejected)
        self.transition("contract_not_imported", contract=rejected)
        return self.request()

    def certify(self, task, dependencies=()):
        target = self.target
        if self.state["mode"] == "cti":
            claim = ("original target proved in hier_top by this closed decomposition: the whole-instance "
                     "cut over-approximates hier_top, every imported C was proved in the provider with no "
                     "assumptions, and every local H was proved in this same cut assuming only that C; "
                     "the local H is a cut-local lemma and is never exported or imported elsewhere")
        elif dependencies:
            claim = "original target proved in hier_top under certified helper H"
        elif target.kind == "helper":
            claim = "helper H proved in hier_top; it may be assumed for original targets"
        else:
            claim = "original target proved in hier_top"
        certificate = {
            "kind": "hierarchy_pilot_certificate", "claim": claim, "target": asdict(target),
            "mode": self.state["mode"], "route": self.state["route"],
            "source_sha256": self.state["source_sha256"], "code_sha256": self.state["code_sha256"],
            "jasper_version": self.state["jasper_version"], "clock_config": self.state["clock_config"],
            "clock": CLOCK, "reset": RESET, "environment": ENVIRONMENT, "review": self.state["review"],
            "target_role": self.state["target_role"],
            "cut": self.state["boundary"] if task.top == HOST else None,
            "cut_control": self.state.get("cut_control") if task.top == HOST else None,
            "contracts": [dict(c) for c in self.state["accepted"]] if task.top == HOST else [],
            "dependencies": list(dependencies), "open_assumptions": [],
            "arm": self.state.get("arm"), "h_binding": self.state.get("h_binding"),
            "direct_h": self.state.get("direct_h"),
            "local_helpers": self.state.get("local_closure", []),
            "sst_role": self.state.get("sst_role"),
            "final_run": task.link(),
            "projection_rules": list(PROJECTION_RULES),
        }
        data = json_bytes(certificate)
        with (self.job / CERTIFICATE).open("xb") as stream:
            stream.write(data)
        self.state["certificate_sha256"] = digest(data)


def source_class(origin):
    if origin.startswith("seeded-control"):
        return "seeded_deterministic_control"
    if origin.startswith("claude-cli:"):
        return "declared_model_response"
    return "other_declared_origin"


def gate_key(gate_record, prefix, name):
    return gate_record["queries"][f"{blocking.COVER_PREFIX}{prefix}_{name}"]["check_key"]


def contract_progress(contract):
    """Old-witness exclusion for an imported C: its exact pre-proof gate, reused.

    The gate ran in the import context itself (the witness job's supports, which are
    the C imported before this one), so no identical query is rerun. A later CEX or
    pending retry does not contradict it; the C's validity rests on its own proof.
    """
    check = contract["gate"]
    return {"old_witness": check["witness"]["trace_sha256"], "excluded": check["verdict"] == "blocked",
            "gate_check_key": gate_key(check["record"], "C", "C0"), "gate_run_id": check["link"]["run_id"],
            "basis": "pre-proof gate in the exact import context plus the independent provider proof"}


def progress_status(gate_assumed, certified_others):
    """Reuse the SAME old gate evidence under a certified context extension.

    `certified_others` must hold only assumptions independently certified in the gate's
    own scope (the caller passes nothing else). If every assumption the gate held is
    still there, adding proved constraints only removes traces, so the blocked witness
    stays excluded. A removed or changed old assumption gives no progress claim.
    """
    old, now = set(gate_assumed), set(certified_others)
    if not old <= now:
        return "recheck_required", sorted(old - now)
    return ("reused_exact_gate" if old == now else "reused_certified_superset"), sorted(now - old)


def helper_progress(gate_record, index, sst_assumed, certified_others):
    """Old-CTI exclusion for an imported H (attribution only; never a validity claim)."""
    status, delta = progress_status(sst_assumed, certified_others)
    return {"gate_check_key": gate_key(gate_record, "H", f"H{index}"), "status": status,
            "added_certified" if status != "recheck_required" else "removed": delta,
            "note": None if status != "recheck_required"
            else "an assumption of the gate is absent from the import; no progress claimed"}


def helper_vocabulary(state):
    """Provider-private names in a provider job; hier_top nets elsewhere."""
    return PROVIDER_VOCABULARY if state.get("context") == "provider" else TOP_VOCABULARY


def provider_target(text, origin):
    """A provider-private H: proved alone in the provider, used only to retry C there."""
    return Target("helper", "HIER_PH_" + digest(text.encode())[:16], text, origin)


def admit_helper(candidate, vocabulary=TOP_VOCABULARY):
    """The pilot's own admission of one validated helper candidate, or raise."""
    expression = admit(candidate.expression, vocabulary, relational=True)
    if set(candidate.signals) != set(expression.names):
        raise ValueError("Listed signals differ from the referenced vocabulary names")
    return expression


def local_target(text, origin):
    """A consumer-local H: same grammar as a global H, a distinct identity and scope."""
    return Target("helper", "HIER_LH_" + digest(text.encode())[:16], text, origin)


def helper_binding(path, candidate_id, arm):
    """Bind one admitted global helper candidate to its SST CTI request/response bytes.

    Only a full-context CTI job of the same arm can supply a global H; a cut-context
    (consumer-local) candidate never leaves its cut.
    """
    cti = Pilot(path)
    state = cti.load()
    if state.get("mode") != "cti":
        raise Refused("--h-from must name a CTI helper job")
    if state.get("context") != "full":
        raise Refused("A consumer-local helper stays in its cut; it is never a global H")
    if state.get("arm") != arm or arm not in ("BH", "M2"):
        raise Refused("The helper job belongs to another arm")
    if state.get("outcome") != "helper_candidates_admitted":
        raise Refused("The helper job admitted no candidate")
    cti.revalidate_cti()
    admitted = cti.admitted_helpers()
    records = [r for r in cti.eligible_helpers() if r["id"] == candidate_id]
    if len(records) != 1:
        raise Refused(f"No admitted, individually gate-blocked helper candidate {candidate_id}")
    index = [r["id"] for r in admitted].index(candidate_id)
    response = state["helper_response"]
    text = records[0]["text"]
    binding = {"cti_job": str(cti.job), "round": state["round"], "candidate_id": candidate_id, "text": text,
               "request_sha256": response["request_sha256"], "response_sha256": response["response_sha256"],
               "origin": response["origin"], "source_class": response["source_class"],
               "sst_role": state["sst_role"], "sst_run_id": state["sst_link"]["run_id"],
               "cti_sha256": state["cti"]["sha256"],
               "gate": {"index": index, "check_key": gate_key(state["helper_gate"]["record"], "H", f"H{index}"),
                        "run_id": state["helper_gate"]["link"]["run_id"],
                        "sst_assumed": [h["target"]["body"] for h in state["sst_assumed_h"]]}}
    target = Target("helper", "HIER_H_" + digest(text.encode())[:16], text, f"cti:{cti.job}#{candidate_id}")
    return target, binding


def build_helper_request(state, job, target):
    """One helper request bound to the pinned sources and one SST-tagged CTI."""
    cti, context = state["cti"], state["context"]
    full = context == "full"
    top = {"full": TOP, "cut": HOST, "provider": PROVIDER}[context]
    vocabulary = helper_vocabulary(state)
    names = ({f"{TOP}.{name}": name for name in TOP_VOCABULARY} if full
             else {f"{PROVIDER}.{name}": name for name in vocabulary} if context == "provider"
             else {f"{HOST}.{HOST_TRACE_NAMES[name]}": name for name in TOP_VOCABULARY})
    # Two different assumption sets: the SST that produced this trace, and the proof each
    # candidate will get. They differ in round 2 (proved H/local H are SST-only context).
    if context == "provider":
        scope = ("Provider-private H: each candidate is asserted alone in hier_b_provider (the cut "
                 "instance under its parent's parameter binding, free inputs), assuming nothing, "
                 "neither the contract in context.target nor another H nor a prior provider H listed "
                 "only in context.proof_context.sst_assumed. Only a proved H is assumed to retry that "
                 "contract in the provider; it is never exported, and the consumer imports only the "
                 "contract. A false or unproved H is discarded and refutes nothing.")
        sst_assumed = [h["text"] for h in state["prior_provider"]]
        proof_assumed = []
    elif full:
        scope = ("Global H: each candidate is asserted alone in the unchanged hier_top, assuming "
                 "nothing (context.proof_context.candidate_proof_assumed is empty), not even a helper "
                 "listed in context.proof_context.sst_assumed, and is assumed for the original target "
                 "only after its own proof. A false or unproved H is discarded and does not refute the "
                 "target.")
        sst_assumed = [h["target"]["body"] for h in state["sst_assumed_h"]]
        proof_assumed = []
    else:
        scope = ("Consumer-local H: each candidate is asserted in this same cut (whole instance dut.b "
                 "free), assuming exactly context.proof_context.candidate_proof_assumed, the certified "
                 "interface C, and nothing else: neither the target, nor another candidate, nor a "
                 "prior-round local H listed only in context.proof_context.sst_assumed. Only a proved "
                 "H is assumed for the target retry in this cut; it is never exported to the provider, "
                 "the full design or another job.")
        proof_assumed = [c["text"] for c in state["accepted"]]
        sst_assumed = proof_assumed + [h["text"] for h in state["prior_local"]]
    context = {
        "sources": {name: (Path(job) / name).read_text(encoding="utf-8") for name in (DESIGN, WRAPPERS)},
        "source_sha256": dict(state["source_sha256"]),
        "target": ({"name": state["contract"]["name"], "native": state["contract"]["name"],
                    "expression": state["contract"]["text"], "namespace": "provider wrapper nets",
                    "kind": "interface contract C pending in the provider",
                    "original_target": target.name,
                    "status": "unchanged; a helper never replaces it"} if context == "provider" else
                   {"name": target.name, "native": target.native(top), "expression": target.body,
                    "namespace": "hier_top nets", "status": "unchanged; a helper never replaces it"}),
        "environment": {"fingerprint": ENVIRONMENT, "free_primary_inputs": ["clk", "rst", "en"],
                        "added_assumptions": "only those listed in context.proof_context"},
        "clock": CLOCK, "reset": RESET,
        "proof_context": {"kind": state["context"], "elaborated_top": top,
                          "cut_instance": HOST_CUT if context == "cut" else None,
                          "sst_assumed": sst_assumed, "candidate_proof_assumed": proof_assumed,
                          "note": "sst_assumed held during the SST query that produced context.trace; "
                                  "candidate_proof_assumed is all each candidate's own proof assumes"},
        "trace": {"kind": "sst_counterexample_to_induction", "tag": "SST", "trace_id": cti["trace_id"],
                  "run_id": state["sst_link"]["run_id"], "vcd_sha256": cti["sha256"],
                  "vcd": Path(cti["copy"]).read_text(encoding="utf-8"),
                  "note": "an SST trace may start outside initialized reachability; it is an induction "
                          "diagnostic, not an initialized counterexample"},
        "route": {"sst_role": state["sst_role"],
                  "note": "diagnostic_after_proved means the target was already proved before this SST"},
        "helper_vocabulary": [{"name": name, "width": width} for name, width in vocabulary.items()],
        "trace_to_vocabulary_names": names,
        "helper_grammar": HELPER_GRAMMAR, "helper_scope": scope, "round": state["round"],
        "response_rules": {"candidates": f"zero to {MAX_HELPERS}; an empty array is a valid answer",
                           "candidate_id_prefix": "h_",
                           "signals": "exactly the vocabulary names the expression references"},
    }
    context["context_sha256"] = digest(json_bytes(context))
    return GenerationRequest.create(
        instructions=(
            "The target in context.target was checked by a separate SST induction query assuming "
            "context.proof_context.sst_assumed, and the SST-tagged trace in context.trace violates it. "
            f"Propose at most {MAX_HELPERS} unproved single-cycle invariants that hold on every "
            "initialized trace and exclude the state this trace starts from. Before any proof the tool "
            "checks natively that each candidate, held on the trace's induction prefix, excludes this exact "
            "trace in the same uninitialized context; one that does not, or cannot be decided, is returned "
            "as feedback and not proved. Use only the names in "
            "context.helper_vocabulary and the operators and literals in context.helper_grammar; this "
            "request's admission refuses everything listed in context.helper_grammar.refused. Each "
            "candidate is proved independently, assuming only context.proof_context.candidate_proof_assumed, "
            "as context.helper_scope states before any use. The tool "
            "checks your exact text and rewrites nothing. Return an empty candidates array if you "
            "cannot justify one."
        ),
        context=context, max_candidates=MAX_HELPERS, task=generation.HELPER_CANDIDATES,
    )


def build_request(state, job):
    """One contract request bound to the pinned sources, the cut CEX and its replay."""
    witness = state["witness"]
    cut, replay = witness["cut"], witness["replay"]
    target = Target(**state["target"])
    samples = [{"frame": i, "first_sample": s[MONITOR_NET], "en": s["en"], "pb_cut_output": s["dut.pb"],
                "pc": s["dut.pc"], "err": s["dut.err"]} for i, s in enumerate(cut["trace"]["samples"])]
    feedback = []
    for row in state["rejected"]:
        entry = {key: row.get(key) for key in ("id", "text", "status", "reason")}
        trace = (row.get("provider") or {}).get("trace") or {}
        if "samples" in trace:
            entry["provider_counterexample"] = trace["samples"]
        feedback.append(entry)
    context = {
        "contract_dialect": VECTOR_DIALECT,
        "sources": {name: (Path(job) / name).read_text(encoding="utf-8") for name in (DESIGN, WRAPPERS)},
        "source_sha256": dict(state["source_sha256"]),
        "target": {"kind": target.kind, "name": target.name, "expression": target.body,
                   "namespace": "hier_top nets", "native_in_cut": cut["target"],
                   "status": "unchanged; a contract is a separate obligation and never replaces it"},
        "environment": {"fingerprint": ENVIRONMENT, "free_primary_inputs": ["clk", "rst", "en"],
                        "added_assumptions": "none"},
        "clock": CLOCK, "reset": RESET,
        "cut": {"instance_in_original_top": CUT_INSTANCE, "instance_in_host": HOST_CUT,
                "module": CUT_MODULE, "parameter_binding": BINDING, "retained": "everything else",
                "boundary": state["boundary"], "semantic_control": state["cut_control"]["statuses"]},
        "trace": {"kind": "initialized_abstract_consumer_counterexample", "run_id": cut["run_id"],
                  "trace_id": cut["trace"]["trace_id"], "length": cut["trace"]["length"],
                  "vcd_sha256": cut["trace"]["sha256"], "samples": samples,
                  "note": "frame 0 is the initialized sample; pb_cut_output was free in this trace"},
        "connected_replay": {"verdict": "unreachable", "run_id": replay["run_id"],
                             "cover": replay["covers"]["cover"],
                             "anchor_controls": {key: replay["covers"]["statuses"][key]
                                                 for key in ANCHOR_EXPECTED},
                             "note": "uncut host, no assumptions, en free, cut outputs pinned per "
                                     "anchored frame, exact target violation at the final frame"},
        "contract_interface": {
            "namespace": VECTOR_NAMESPACE, "elaborated_group_top": PROVIDER, "cut_host_top": HOST,
            "signals": [
                {"name": "en", "width": 1, "signedness": "unsigned", "kind": "cut_instance_input",
                 "cut_boundary_net": CONTRACT_TO_HOST["en"], "cut_instance": HOST_CUT},
                {"name": "ph", "width": 2, "signedness": "unsigned", "kind": "cut_instance_output",
                 "cut_boundary_net": CONTRACT_TO_HOST["ph"], "cut_instance": HOST_CUT}]},
        "contract_grammar": GRAMMAR,
        "accepted": [{key: row[key] for key in ("id", "text", "provider_run_id")}
                     for row in state["accepted"]],
        "prior_attempts": feedback, "round": state["round"],
        "dropped_local_helpers": {
            "helpers": witness.get("local_helpers", []),
            "note": "consumer-local lemmas assumed only in the local retry that produced this witness; "
                    "dropped on return to this core: not assumed in any later cut query, never contract "
                    "vocabulary and never exported",
        },
        "response_rules": {"candidates": "zero or one; an empty array is a valid answer",
                           "candidate_id_prefix": "c_",
                           "signals": "exactly the interface names the expression references"},
    }
    context["context_sha256"] = digest(json_bytes(context))
    return GenerationRequest.create(
        instructions=(
            "The target in context.target failed in an abstract consumer where the whole instance "
            "dut.b was cut free by one stopat; every other instance, wire and assertion was retained. "
            "Anchored replay of the cut output values with the same violation at the final frame, in "
            "the unmodified connected design under the original environment, was unreachable, so this "
            "failure is an artifact of the cut. Propose at most one unproved interface contract over "
            "the instance ports in context.contract_interface that excludes this behaviour without "
            "excluding anything the real instance can do. It is proved on its own in a wrapper that "
            "only re-applies the parent's parameter binding before anything is imported; a contract "
            "that fails there is discarded and does not refute the target. Before that proof the tool "
            "checks natively, in this same cut, that your contract excludes this exact witness; one that "
            "does not, or cannot be decided, is returned as feedback and not proved. Imported contracts in "
            "context.accepted stay assumed. Use only the names, widths and operators in "
            "context.contract_grammar; the tool checks your text verbatim. Return an empty candidates "
            "array if you cannot justify one."
        ),
        context=context, max_candidates=1, task=CONTRACT_CANDIDATES,
    )


# --- commands ------------------------------------------------------------------------

def settings_from(args):
    if not 0 < args.time_limit <= 120 or not 0 < args.timeout <= 600 or args.jobs not in (1, 2):
        raise Refused("Time limit must be in (0, 120] s, watchdog in (0, 600] s and jobs 1 or 2")
    if args.timeout < args.time_limit + 30:
        raise Refused("The watchdog must exceed the prove time limit by at least 30 s")
    return {"time_limit": args.time_limit, "timeout": args.timeout, "jobs": args.jobs,
            "max_rounds": getattr(args, "max_rounds", 0)}


def certified_helper(path, arm):
    """Revalidate an H job's certificate and linked proof; only a proved helper may be assumed.

    The certificate target must equal the state target, the target must rederive
    its own identity, and the certified final run (with its cut control and every
    closed provider C) must re-read as proved from the job's own files. A generated
    H must still bind to its SST CTI request/response bytes; an unbound H must be a
    labelled seeded control. H is never re-proved globally here, which would change
    the modular attribution. The H job's arm must equal the importing arm.
    """
    pilot = Pilot(path)
    state = pilot.load()
    # Consumer-local H (mode cti) is never a global helper, whatever its certificate says.
    if state.get("mode") not in ("full", "core"):
        raise Refused("Only a full or core H job can supply a global helper")
    if state.get("arm") not in ("BH", "M2") or state.get("arm") != arm:
        raise Refused("A helper may only be imported by a BH/M2 job of its own arm")
    binding = state.get("h_binding")
    if binding is None:
        if not state["target"].get("origin", "").startswith("seeded-control"):
            raise Refused("An unbound helper must be a labelled seeded control")
    else:
        rebound, fresh = helper_binding(binding["cti_job"], binding["candidate_id"], arm)
        if fresh != binding or asdict(rebound) != state["target"]:
            raise Refused("The helper's CTI binding changed")
    certificate, data = sealed_certificate(pilot)
    target = validated_target(state["target"])
    if (target.kind != "helper" or state.get("outcome") not in PROVED
            or state.get("dependencies") or certificate.get("dependencies")):
        raise Refused("The helper job did not certify this unconditional helper H")
    pilot.revalidate_final(certificate)
    return target, {"job": str(pilot.job), "certificate_sha256": digest(data), "target": asdict(target),
                    "final_run": certificate["final_run"], "arm": arm, "h_binding": binding}


def blocking_gate(cti_job, candidate_id, expression=None):
    """Stable read-only API (M2 driver): one helper candidate's pre-proof gate, recomputed.

    `expression`, when given, must equal the admitted candidate's exact text.

    The verdict is re-derived from the job's admitted candidate bytes, its SST trace and
    projection bytes, the re-rendered gate script and the runner's own result; stored
    JSON verdicts are never trusted. `eligible` is True only for an individually
    `blocked` candidate. The joint verdict is informational and licenses nothing.
    Launches no native call. Route attribution is helper_binding's job, not this one.
    """
    job = Pilot(cti_job)
    state = job.load()
    if state.get("mode") != "cti" or not state.get("helper_gate"):
        raise Refused("Not a CTI helper job with a blocking gate")
    job.revalidate_cti(route=False)
    admitted = job.admitted_helpers()
    ids = [r["id"] for r in admitted]
    if candidate_id not in ids:
        raise Refused(f"No admitted helper candidate {candidate_id}")
    index = ids.index(candidate_id)
    if expression is not None and admitted[index]["text"] != expression:
        raise Refused(f"{candidate_id} is admitted with another formula")
    fresh = job.gate_reread(job.helper_gate_spec(admitted), state["helper_gate"])
    verdict = fresh["verdicts"][f"H{index}"]
    return {"job": str(job.job), "candidate_id": candidate_id, "expression": admitted[index]["text"],
            "context": state["context"], "status": verdict,
            "eligible": verdict == "blocked", "check_key": gate_key(fresh["record"], "H", f"H{index}"),
            "gate_run_id": fresh["link"]["run_id"], "joint": fresh["joint"],
            "joint_note": "informational only; eligibility is individual", "context_problems": fresh["context_problems"]}


def sealed_certificate(pilot):
    """A loaded job's certificate: sealed by the state hash and agreeing with its identity fields."""
    state = pilot.state
    try:
        data = (pilot.job / CERTIFICATE).read_bytes()
        certificate = json.loads(data)
    except (OSError, ValueError) as error:
        raise Refused(f"Certificate unreadable: {error}") from error
    if digest(data) != state.get("certificate_sha256"):
        raise Refused("The certificate bytes changed")
    if certificate.get("target") != state["target"] or any(
            certificate.get(key) != state.get(key)
            for key in ("source_sha256", "code_sha256", "jasper_version", "arm", "h_binding", "direct_h")):
        raise Refused("The certificate identity differs from the job")
    return certificate, data


def audit(path):
    """Uniform read-only audit of any certified final proof: seal, then the same revalidation."""
    pilot = Pilot(path)
    state = pilot.load()
    if state.get("outcome") not in PROVED + ("q_proved_under_certified_contracts_and_local_h",):
        raise Refused("The job certified no final proof")
    certificate, data = sealed_certificate(pilot)
    pilot.revalidate_final(certificate)
    return {"audit": "revalidated", "job": str(pilot.job), "outcome": state["outcome"], "arm": state.get("arm"),
            "claim": certificate["claim"], "certificate_sha256": digest(data),
            "final_run": certificate["final_run"], "dependencies": certificate.get("dependencies"),
            "contracts": [c["text"] for c in certificate.get("contracts") or []],
            "local_helpers": [h["text"] for h in certificate.get("local_helpers") or []],
            "note": "re-reads linked native results through the same evaluators; launches no native call"}


def chosen_target(args):
    """An original P, a labelled seeded H, or a generated H bound to its CTI job."""
    if args.h_from is None:
        if args.h_id is not None:
            raise Refused("--h-id needs --h-from")
        return make_target(args.target, args.h_expression, args.h_origin), None
    if args.target != "H" or args.h_expression is not None or args.h_origin is not None or not args.h_id:
        raise Refused("--h-from takes --target H and --h-id only")
    return helper_binding(args.h_from, args.h_id, args.arm)


def bind_role(pilot, binding):
    if binding is not None:
        pilot.state["h_binding"] = binding
        pilot.state["target_role"] = (f"helper bound to SST CTI ({binding['sst_role']}); "
                                      f"candidate source {binding['source_class']}")


def command_full(args, launcher=None):
    if args.arm not in ("B0", "BH", "M2"):
        raise Refused("Full-design proofs belong to B0, BH or M2")
    target, binding = chosen_target(args)
    jobs = args.assume_h_job or []
    if args.arm == "B0" and (target.kind == "helper" or jobs):
        raise Refused("B0 receives no helper")
    if jobs and target.kind != "original":
        raise Refused("Only an original target may be proved under a certified H")
    # Two bounded rounds of at most MAX_HELPERS each: every certified H is kept, none dropped.
    if len(jobs) > MAX_HELPERS * MAX_HELPER_ROUNDS or len(set(map(str, jobs))) != len(jobs):
        raise Refused(f"At most {MAX_HELPERS * MAX_HELPER_ROUNDS} distinct certified H jobs")
    helpers = [certified_helper(job, args.arm) for job in jobs]
    pilot = Pilot(args.job, launcher, args.workspace_root)
    state = pilot.create("full", target, args.route, settings_from(args), args.arm)
    bind_role(pilot, binding)
    # Each H was proved alone; assuming several independently proved H is sound.
    state["dependencies"] = [record for _, record in helpers]
    # Old-CTI exclusion per imported H: every other imported H is independently certified in
    # the same full scope, so the gate is reused if all its SST assumptions are still there.
    state["progress"] = []
    for _, record in helpers:
        if record.get("h_binding"):
            gating = record["h_binding"]["gate"]
            status, delta = progress_status(gating["sst_assumed"], [h.body for h, r in helpers if r is not record])
            state["progress"].append(dict(gating, job=record["job"], status=status, delta=delta))
    purpose = ("p_under_certified_h" if helpers else
               "direct_h_full" if target.kind == "helper" else "b0_full")
    task = pilot.full(target, [helper.body for helper, _ in helpers], purpose)
    pilot.state["target_link"] = task.link()
    pilot.transition("full", task=asdict(task))
    if task.verdict == "proved":
        pilot.certify(task, state["dependencies"])
        return pilot.finish("p_proved_under_certified_h" if helpers else "proved_full")
    if task.verdict == "refuted":
        if target.kind == "helper":
            return pilot.finish("helper_refuted_p_unaffected")
        return pilot.finish("original_target_refuted_under_certified_h" if helpers
                            else "original_target_refuted")
    return pilot.finish("unresolved_full_pending", reason=task.reason)


def direct_h_predecessor(path, target, binding, jobs):
    """The direct short proof of exactly this H in M2 that stayed natively pending.

    Only that licenses a NATURAL M2 modular core. A proved, refuted or refused-evidence
    pending direct attempt, another H, another binding, another arm or a provider-private
    or local H job cannot. The direct budget is whatever the driver chose; only the
    engine jobs must match so the two contexts stay comparable.
    """
    direct = Pilot(path)
    state = direct.load()
    link = state.get("target_link") or {}
    if ((state.get("mode"), state.get("arm")) != ("full", "M2") or link.get("purpose") != "direct_h_full"
            or state["target"] != asdict(target) or state.get("h_binding") != binding
            or state.get("dependencies") or state["settings"]["jobs"] != jobs):
        raise Refused("--direct-h-job is not a direct M2 attempt of this exact H and binding")
    if binding is not None:
        rebound, fresh = helper_binding(binding["cti_job"], binding["candidate_id"], "M2")
        if fresh != binding or asdict(rebound) != state["target"]:
            raise Refused("The direct attempt's H binding changed")
    task = direct.revalidate_full_verdict()
    if (task.verdict != "pending" or not task.reason.startswith("native:")
            or state.get("outcome") != "unresolved_full_pending"):
        raise Refused(f"The direct H attempt is not natively pending ({task.verdict}: {task.reason})")
    return {"job": str(direct.job), "target_link": link, "run_id": task.run_id, "reason": task.reason,
            "time_limit": state["settings"]["time_limit"], "jasper_version": state.get("jasper_version")}


def command_start(args, launcher=None):
    if args.arm not in ("BC", "M1", "M2"):
        raise Refused("The contract core belongs to BC, M1 or M2")
    target, binding = chosen_target(args)
    if (target.kind == "helper") != (args.arm == "M2"):
        raise Refused("Only M2 runs the core with Q=H; BC and M1 run it on an original P")
    if not 1 <= args.max_rounds <= 5:
        raise Refused("--max-rounds must be between 1 and 5")
    settings = settings_from(args)
    direct = None
    if args.direct_h_job is not None:
        if (args.arm, args.route) != ("M2", "natural"):
            raise Refused("--direct-h-job licenses only a natural M2 core")
        direct = direct_h_predecessor(args.direct_h_job, target, binding, settings["jobs"])
    elif (args.arm, args.route) == ("M2", "natural"):
        raise Refused("A natural M2 core needs --direct-h-job (a natively pending direct H attempt); "
                      "without one use --route forced_diagnostic")
    pilot = Pilot(args.job, launcher, args.workspace_root)
    pilot.create("core", target, args.route, settings, args.arm)
    bind_role(pilot, binding)
    if direct is not None:
        pilot.state.update(direct_h=direct, jasper_version=direct["jasper_version"])
    control = pilot.cut_control()
    pilot.state["cut_control"] = dict(control.link(), statuses=control.covers.get("statuses"),
                                      role="mechanism_overhead_control")
    pilot.transition("cut_control", task=asdict(control))
    if control.verdict != "validated":
        return pilot.finish("unresolved_cut_control_failed", reason=control.reason)
    task = pilot.consumer(target, [])
    pilot.state["target_link"] = task.link()
    return pilot.after_cut(task)


def command_resume(args, launcher=None):
    pilot = Pilot(args.job, launcher, args.workspace_root)
    pilot.load()
    return pilot.resume(args.response, args.request_sha256, args.response_origin)


def sst_predecessor(path, contract_id=None):
    """Where an SST may run, from a revalidated predecessor; never after a refutation.

    Full context (BH/M2): a full job whose P is proved (diagnostic) or natively
    pending, optionally under certified H (round 2). Cut context (M1): a core job whose
    last abstract consumer under certified C is proved or natively pending, or a
    previous M1 cut job whose retry stayed pending under local H (round 2). A cut CEX
    goes to replay/refinement, never to a helper. Provider context (M1): a core job's
    parked, natively pending C; an accepted C named by `contract_id` (diagnostic only,
    never replacing its proof); or a previous provider job whose C retry stayed pending
    under provider H (round 2). A provider CEX refines C and is never a CTI.
    """
    after = Pilot(path)
    state = after.load()
    arm, mode = state.get("arm"), state.get("mode")
    if arm not in HELPER_ARMS:
        raise Refused("SST/helper steps belong to BH, M1 or M2 only")
    target = validated_target(state["target"])
    if target.kind != "original":
        raise Refused("SST runs on an original target only; Q=H uses the M2 core")
    spec = {"arm": arm, "after": {"job": str(after.job), "mode": mode}, "target": target,
            "accepted": [], "prior_local": [], "sst_assumed_h": [], "boundary": None,
            "cut_control": None, "jasper_version": state.get("jasper_version"), "round": 1,
            "contract": None, "prior_provider": []}
    provider_core = mode == "core" and arm == "M1" and (
        state.get("phase") == "provider_pending" or contract_id is not None)
    if contract_id is not None and not provider_core:
        raise Refused("--contract-id names a C of an M1 core job only")
    if provider_core:
        after.revalidate_imports()
        if state.get("phase") == "provider_pending":
            contract = state["provider_pending"]
            if contract_id not in (None, contract["id"]):
                raise Refused("The parked C has another id")
            task = after.revalidate_pending_contract(contract)
        else:
            matches = [c for c in state["accepted"] if c["id"] == contract_id]
            if len(matches) != 1 or matches[0].get("provider_helper_job"):
                raise Refused("--contract-id must name a C certified directly in the provider")
            contract = matches[0]
            task = after.contract_proof(contract, "certified", "proved")
        spec.update(context="provider", boundary=state["boundary"],
                    contract={"id": contract["id"], "text": contract["text"], "name": contract_name(contract["text"])})
        spec["after"].update(core_job=str(after.job), contract_id=contract_id)
    elif mode == "cti" and arm == "M1" and state.get("context") == "provider":
        if state.get("outcome") != "provider_c_pending_under_h" or state["round"] >= MAX_HELPER_ROUNDS:
            raise Refused(f"Only a pending C retry under provider H, within {MAX_HELPER_ROUNDS} rounds")
        after.revalidate_cti()
        after.revalidate_provider_helpers(after.state["provider_proved"])
        task = after.revalidate_provider_retry()
        spec.update(context="provider", boundary=state["boundary"], contract=state["contract"],
                    round=state["round"] + 1, prior_provider=state["prior_provider"] + state["provider_proved"])
        spec["after"]["core_job"] = state["after"]["core_job"]
    elif mode == "full" and arm in ("BH", "M2"):
        task = after.revalidate_full_verdict()
        deps = state.get("dependencies") or []
        if any((dep.get("h_binding") or {}).get("round", 1) >= MAX_HELPER_ROUNDS for dep in deps):
            raise Refused(f"At most {MAX_HELPER_ROUNDS} helper rounds")
        spec.update(context="full", sst_assumed_h=deps, round=2 if deps else 1)
    elif mode == "core" and arm == "M1":
        if state.get("outcome") not in ("q_proved_under_certified_contracts", "q_proved_cut_unconditional",
                                        "unresolved_cut_pending"):
            raise Refused("A cut CEX or an open contract round is never cured by a helper")
        task = after.revalidate_core_verdict()
        spec.update(context="cut", accepted=state["accepted"], boundary=state["boundary"],
                    cut_control=state["cut_control"])
        spec["after"]["core_job"] = str(after.job)
    elif mode == "cti" and arm == "M1" and state.get("outcome") == "q_pending_under_local_h":
        if state["round"] >= MAX_HELPER_ROUNDS:
            raise Refused(f"At most {MAX_HELPER_ROUNDS} helper rounds")
        after.revalidate_cti()
        after.revalidate_cut_inputs()
        after.revalidate_locals(after.state["local_proved"])
        task = after.revalidate_retry()
        spec.update(context="cut", accepted=state["accepted"], boundary=state["boundary"],
                    cut_control=state["cut_control"], round=state["round"] + 1,
                    prior_local=state["prior_local"] + state["local_proved"])
        spec["after"]["core_job"] = state["after"]["core_job"]
    else:
        raise Refused("No supported SST predecessor for this job and arm")
    if task.verdict == "refuted":
        raise Refused("The goal is refuted: a counterexample is not a CTI")
    if task.verdict == "pending" and not task.reason.startswith("native:"):
        raise Refused("The goal is pending only through refused evidence")
    spec["sst_role"] = SST_ROLES[task.verdict]
    spec["route"] = state["route"]
    return spec


def command_cti(args, launcher=None):
    spec = sst_predecessor(args.after_job, args.contract_id)
    target = spec.pop("target")
    pilot = Pilot(args.job, launcher, args.workspace_root)
    state = pilot.create("cti", target, spec.pop("route"), settings_from(args), spec.pop("arm"))
    state.update(spec, candidates=[], local_proved=[], local_closure=[], provider_proved=[],
                 provider_closure=[])
    state["clock_config"] = {}
    top, body, native, assumed, local = pilot.sst_spec(target)
    result, script = pilot.call("sst_cti", top, body)
    task = pilot.evaluate_sst(result, script, native, assumed, local)
    state["sst_link"] = task.link()
    pilot.transition("sst_cti", task=asdict(task), sst_role=state["sst_role"])
    if task.verdict == "no_cti":
        return pilot.finish("no_usable_cti", reason=task.reason)
    if task.verdict != "cti":
        return pilot.finish("unresolved_sst_error", reason=task.reason)
    state["cti"] = task.trace
    package = build_helper_request(state, pilot.job, target)
    path = pilot.job / "requests" / f"helper-round-{state['round']:02d}.json"
    path.parent.mkdir(exist_ok=True)
    with path.open("xb") as stream:
        stream.write(package.payload)
    state["helper_request"] = {"path": str(path), "sha256": digest(package.payload)}
    state.update(phase="awaiting_helper", pending=dict(state["helper_request"], round=state["round"]))
    pilot.transition("helper_requested", request=state["pending"])
    return "awaiting_helper"


def command_resume_helper(args, launcher=None):
    pilot = Pilot(args.job, launcher, args.workspace_root)
    state = pilot.load()
    pending = state.get("pending")
    if state.get("mode") != "cti" or state["phase"] != "awaiting_helper" or not pending:
        raise Refused("This job is not awaiting a helper response")
    if args.request_sha256 != pending["sha256"] or sha_file(pending["path"]) != pending["sha256"]:
        raise Refused("The response does not answer this job's pending helper request bytes")
    if not args.response_origin.strip():
        raise Refused("A truthful --response-origin is required")
    pilot.revalidate_cti()
    raw = Path(args.response).read_bytes()
    copy = pilot.job / "responses" / f"helper-round-{state['round']:02d}.json"
    copy.parent.mkdir(exist_ok=True)
    with copy.open("xb") as stream:
        stream.write(raw)
    state["helper_response"] = {"copy": str(copy), "response_sha256": digest(raw),
                                "request_sha256": pending["sha256"], "origin": args.response_origin,
                                "source_class": source_class(args.response_origin)}
    state["pending"], state["phase"] = None, "running"
    request = GenerationRequest(Path(pending["path"]).read_bytes(), MAX_HELPERS, generation.HELPER_CANDIDATES)
    try:
        candidates = generation.validate_response(request, raw)["candidates"]
    except (ValueError, RecursionError) as error:
        return pilot.finish("no_admissible_helper", reason=str(error))
    seen = set()
    for candidate in candidates:
        record = {"id": candidate.id, "text": candidate.expression, "rationale": candidate.rationale}
        try:
            admit_helper(candidate, helper_vocabulary(state))
            if candidate.expression in seen:
                raise ValueError("Duplicate helper text")
            seen.add(candidate.expression)
            record["status"] = "admitted"
        except ValueError as error:
            record.update(status="inadmissible", reason=str(error))
        state["candidates"].append(record)
    if not any(record["status"] == "admitted" for record in state["candidates"]):
        return pilot.finish("no_admissible_helper")
    # Pre-proof eligibility: one gate call for the admitted batch against its SST CTI.
    # Only an individually blocked H may go on to its independent proof; the joint
    # verdict is recorded for information and licenses nothing.
    admitted = pilot.admitted_helpers()
    check = pilot.gate_call(pilot.helper_gate_spec(admitted))
    state["helper_gate"] = check
    for index, record in enumerate(admitted):
        record["gate"] = check["verdicts"][f"H{index}"]
    pilot.transition("blocking_gate", verdicts=check["verdicts"], joint=check["joint"], link=check["link"])
    if not any(record["gate"] == "blocked" for record in admitted):
        return pilot.finish("no_blocking_helper")
    return pilot.finish("helper_candidates_admitted")


def eligible_or_feedback(pilot):
    """Gate-eligible helpers for proof; every other admitted one is kept as feedback only."""
    eligible = pilot.eligible_helpers()
    ids = {record["id"] for record in eligible}
    pilot.state["gate_feedback"] = [{"id": r["id"], "text": r["text"], "gate": r.get("gate")}
                                    for r in pilot.admitted_helpers() if r["id"] not in ids]
    return eligible


def batch_progress(pilot, proved, fixed_texts, closure):
    """Per proved H: exact gate reuse only if the import adds nothing beyond the gate's context."""
    admitted = [r["id"] for r in pilot.admitted_helpers()]
    sst_assumed = pilot.state["helper_gate"]["record"]["source"]["sst_assumed"]
    rows = []
    for record in proved:
        others = fixed_texts + [h["text"] for h in closure if h["name"] != record["name"]]
        rows.append(dict(helper_progress(pilot.state["helper_gate"]["record"], admitted.index(record["id"]),
                                         sst_assumed, others), name=record["name"]))
    return rows


def command_prove_local(args, launcher=None):
    """M1 consumer-local H: each proved alone under exactly the certified C, then Q retried."""
    pilot = Pilot(args.job, launcher, args.workspace_root)
    state = pilot.load()
    if (state.get("mode"), state.get("context"), state.get("arm")) != ("cti", "cut", "M1"):
        raise Refused("Local helpers belong to an M1 cut-context CTI job only")
    if state.get("outcome") != "helper_candidates_admitted" or state.get("local_attempts"):
        raise Refused("This job has no fresh admitted local helper candidates")
    target = pilot.revalidate_cti()
    pilot.revalidate_cut_inputs()
    contracts = state["accepted"]
    attempts = []
    for record in eligible_or_feedback(pilot):
        origin = f"local-cti:{pilot.job}#{record['id']}"
        helper = local_target(record["text"], origin)
        task = pilot.consumer(helper, contracts, purpose="local_helper")
        attempts.append({"id": record["id"], "text": record["text"], "origin": origin, "name": helper.name,
                         "host_text": helper.expression.render(HOST_NAMES), "verdict": task.verdict,
                         "reason": task.reason, "link": task.link()})
    state["local_attempts"] = attempts
    state["local_proved"] = [a for a in attempts if a["verdict"] == "proved"]
    pilot.transition("local_helpers", attempts=attempts)
    if not state["local_proved"]:
        return pilot.finish("local_h_none_proved")
    # Before import: C, prior-round local H and these local proofs all rederive.
    pilot.revalidate_cut_inputs()
    pilot.revalidate_locals(state["local_proved"])
    state["local_closure"] = state["prior_local"] + state["local_proved"]
    state["progress"] = batch_progress(pilot, state["local_proved"], [c["text"] for c in contracts],
                                       state["local_closure"])
    task = pilot.consumer(target, contracts, state["local_closure"], purpose="abstract_consumer_local_h")
    state["retry_link"] = task.link()
    pilot.transition("local_retry", task=asdict(task))
    if task.verdict == "proved":
        pilot.certify(task)
        return pilot.finish("q_proved_under_certified_contracts_and_local_h")
    if task.verdict == "refuted":
        # A real cut trace under C: contract refinement territory, never another helper.
        # `resume-local` hands it back to the core's own replay/refinement path.
        return pilot.finish("unresolved_cut_cex_under_local_h")
    return pilot.finish("q_pending_under_local_h", reason=task.reason)


def command_prove_provider(args, launcher=None):
    """M1 provider-private H: each proved alone in the provider, then the C retried under them."""
    pilot = Pilot(args.job, launcher, args.workspace_root)
    state = pilot.load()
    if (state.get("mode"), state.get("context"), state.get("arm")) != ("cti", "provider", "M1"):
        raise Refused("Provider helpers belong to an M1 provider-context CTI job only")
    if state.get("outcome") != "helper_candidates_admitted" or state.get("provider_attempts"):
        raise Refused("This job has no fresh admitted provider helper candidates")
    pilot.revalidate_cti()
    contract = state["contract"]
    attempts = []
    for record in eligible_or_feedback(pilot):
        origin = f"provider-cti:{pilot.job}#{record['id']}"
        helper = provider_target(record["text"], origin)
        # Alone in the provider: no C, no peer H, no prior-round H.
        task = pilot.provider_proof(helper.name, helper.body, purpose="provider_helper")
        attempts.append({"id": record["id"], "text": record["text"], "origin": origin, "name": helper.name,
                         "verdict": task.verdict, "reason": task.reason, "link": task.link()})
    state["provider_attempts"] = attempts
    state["provider_proved"] = [a for a in attempts if a["verdict"] == "proved"]
    pilot.transition("provider_helpers", attempts=attempts)
    if not state["provider_proved"]:
        return pilot.finish("provider_h_none_proved")
    pilot.revalidate_provider_helpers(state["provider_proved"])
    state["provider_closure"] = state["prior_provider"] + state["provider_proved"]
    state["progress"] = batch_progress(pilot, state["provider_proved"], [], state["provider_closure"])
    task = pilot.provider_proof(contract["name"], contract["text"], state["provider_closure"],
                                purpose="provider_contract_under_h")
    state["provider_retry_link"] = task.link()
    pilot.transition("provider_retry", task=asdict(task))
    natural = state["sst_role"] == NATURAL_ROLE
    if task.verdict == "proved":
        # A diagnostic retry of an already certified C never replaces that C's proof.
        return pilot.finish("provider_c_proved_under_h" if natural else "provider_diagnostic_c_proved_under_h")
    if task.verdict == "refuted":
        # Proved H only restrict traces, so this is a genuine provider CEX: C is false.
        return pilot.finish("provider_c_refuted_under_h")
    return pilot.finish("provider_c_pending_under_h", reason=task.reason)


def provider_job_for(core, path):
    """A natural provider-helper job of exactly this core's parked C (round 1 or 2)."""
    job = Pilot(path)
    state = job.load()
    if ((state.get("mode"), state.get("context"), state.get("arm")) != ("cti", "provider", "M1")
            or state["after"].get("core_job") != str(core.job) or state.get("sst_role") != NATURAL_ROLE
            or state["contract"]["id"] != core.state["provider_pending"]["id"]):
        raise Refused("The provider job does not belong to this core's parked C")
    return job


def command_resume_provider(args, launcher=None):
    """Return a parked C to the core: import it if proved under provider H, else refine.

    The consumer imports only C. Its provider H stay in the provider job as C's
    dependencies. Without a usable provider-helper result the C is refined like any
    unproved C (a false H never refutes C or P).
    """
    pilot = Pilot(args.job, launcher, args.workspace_root)
    state = pilot.load()
    if state.get("arm") != "M1" or state.get("phase") != "provider_pending":
        raise Refused("This core has no parked provider C")
    pilot.revalidate_imports()
    pending = state["provider_pending"]
    pilot.revalidate_pending_contract(pending)
    record = dict(pending, provider_helper_job=None, provider_helper_outcome="not_attempted")
    if args.provider_job is not None:
        job = provider_job_for(pilot, args.provider_job)
        outcome = job.state.get("outcome")
        record.update(provider_helper_job=str(job.job), provider_helper_outcome=outcome)
        if outcome == "provider_c_proved_under_h":
            # The same snapshot-based route check that every later import and audit repeats.
            job.revalidate_provider_route(pilot.job, pending)
            task = job.revalidate_provider_closure()
            contract = dict(pending, status="certified", provider_run_id=task.run_id, provider_target=task.target,
                            provider_kind=task.kind, provider=task.link(), provider_helper_job=str(job.job),
                            provider_helpers=job.state["provider_closure"], parked=dict(pending),
                            progress=contract_progress(pending),
                            provider_route={"sst_role": job.state["sst_role"], "sst_run": job.state["sst_link"]["run_id"],
                                            "parked_run": pending["provider_run_id"], "round": job.state["round"]})
            state["accepted"].append(contract)
            state.update(provider_pending=None, phase="running", outcome=None)
            pilot.transition("provider_resumed", contract=contract)
            target = pilot.revalidate_imports()
            return pilot.after_cut(pilot.consumer(target, state["accepted"]))
        if outcome == "provider_c_refuted_under_h":
            job.revalidate_provider_route(pilot.job, pending, outcome)
            job.revalidate_provider_helpers(job.state["provider_proved"])
            if job.revalidate_provider_retry().verdict != "refuted":
                raise Refused("The provider retry no longer re-reads as refuted")
            state.update(provider_pending=None, phase="running", outcome=None)
            return pilot.refine(dict(record, status="refuted_in_provider_under_h"))
    state.update(provider_pending=None, phase="running", outcome=None)
    return pilot.refine(dict(record, status="unproved_in_provider"))


def command_resume_local(args, launcher=None):
    """Hand a consumer-local retry CEX back to the SAME core replay/refinement path.

    The handoff fully revalidates the local job while the core still stands where the
    local job read it, then records that attestation. All certified C stay; the local H
    leave the active consumer assumptions (their proofs remain in the local job).
    """
    pilot = Pilot(args.job, launcher, args.workspace_root)
    state = pilot.load()
    if state.get("arm") != "M1" or state.get("mode") != "core":
        raise Refused("Only an M1 core takes a local retry CEX back")
    if state.get("outcome") != "unresolved_cut_pending":
        raise Refused("Only a natively pending core can take a local retry CEX back")
    returns = state.setdefault("local_returns", [])
    if len(returns) >= MAX_HELPER_ROUNDS:
        raise Refused(f"At most {MAX_HELPER_ROUNDS} local returns per core")
    local = Pilot(args.local_job)
    local_state = local.load()
    if ((local_state.get("mode"), local_state.get("context"), local_state.get("arm")) != ("cti", "cut", "M1")
            or local_state["after"].get("core_job") != str(pilot.job)
            or local_state.get("outcome") != "unresolved_cut_cex_under_local_h"
            or any(r["local_job"] == str(local.job) for r in returns)):
        raise Refused("Not an unreturned local retry CEX of this core")
    pilot.revalidate_imports()
    local.revalidate_cti()
    local.revalidate_cut_inputs()
    local.revalidate_locals(local_state["local_proved"])
    task = local.revalidate_retry()
    if task.verdict != "refuted" or task.run_id != local_state["retry_link"]["run_id"]:
        raise Refused(f"The local retry no longer re-reads as an initialized cut CEX: {task.reason}")
    record = {"local_job": str(local.job), "retry_link": task.link(), "trace_sha256": task.trace["sha256"],
              "local_helpers": [h["text"] for h in local_state["local_closure"]],
              "accepted_ids": [c["id"] for c in state["accepted"]], "sst_role": local_state["sst_role"],
              "note": "local job revalidated at this handoff; its route is attested here, not re-derived later"}
    returns.append(record)
    state.update(phase="running", outcome=None)
    pilot.transition("local_return", record=record)
    return pilot.replay_route(task, {"local_helpers": record["local_helpers"],
                                     "source": "consumer_local_retry_cex"})


def report(job):
    state = json.loads((Path(job) / STATE).read_bytes())
    calls = []
    path = Path(job) / CALLS
    if path.exists():
        calls = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]
    measured = [c["elapsed_seconds"] for c in calls if isinstance(c.get("elapsed_seconds"), (int, float))]
    overhead = [c.get("elapsed_seconds") for c in calls if c.get("role") == "mechanism_overhead_control"]
    return {
        "job": str(job), "mode": state["mode"], "route": state["route"], "target": state["target"],
        "arm": state.get("arm"), "context": state.get("context"), "sst_role": state.get("sst_role"),
        "h_binding": state.get("h_binding"),
        "helper_candidates": [{k: c.get(k) for k in ("id", "text", "status", "reason")}
                              for c in state.get("candidates", [])],
        "local_helpers": [{k: a.get(k) for k in ("name", "text", "verdict")}
                          for a in state.get("local_attempts", [])],
        "provider_helpers": [{k: a.get(k) for k in ("name", "text", "verdict")}
                             for a in state.get("provider_attempts", [])],
        "provider_contract": state.get("contract"),
        "direct_h": state.get("direct_h"),
        "helper_gate": None if not state.get("helper_gate") else {
            "verdicts": state["helper_gate"]["verdicts"], "joint": state["helper_gate"]["joint"],
            "run_id": state["helper_gate"]["link"]["run_id"]},
        "gate_feedback": state.get("gate_feedback"),
        "progress": state.get("progress"),
        "provider_pending": (state.get("provider_pending") or {}).get("text"),
        "local_returns": [{k: r.get(k) for k in ("local_job", "trace_sha256", "local_helpers")}
                          for r in state.get("local_returns", [])],
        "provider_local_m1": state.get("provider_local_m1"),
        "target_role": state.get("target_role"), "cut_control": (state.get("cut_control") or {}).get("statuses"),
        "mechanism_overhead_call_seconds": overhead,
        "phase": state["phase"], "outcome": state["outcome"], "round": state["round"],
        "pending_request": state["pending"], "accepted": [c["text"] for c in state["accepted"]],
        "rejected": [{k: r.get(k) for k in ("text", "status", "origin")} for r in state["rejected"]],
        "dependencies": state.get("dependencies"), "certificate_sha256": state.get("certificate_sha256"),
        "calls": [{k: c.get(k) for k in ("sequence", "purpose", "role", "run_id", "outcome",
                                          "elapsed_seconds", "engine_jobs", "hostname")} for c in calls],
        "accumulated_call_seconds": sum(measured) if len(measured) == len(calls) else None,
        "timing_note": "sum of per-call runner spans, not case latency; unknown if any call is unmeasured",
    }


def main(argv=None, launcher=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    actions = parser.add_subparsers(dest="action", required=True)
    full = actions.add_parser("full", help="one full-design proof: B0, direct H, or P under certified H")
    start = actions.add_parser("start", help="contract-proof core: cut, replay, first request")
    resume = actions.add_parser("resume", help="admit one saved contract response and continue")
    cti = actions.add_parser("cti", help="one SST query after a proved/pending goal; bound helper request")
    resume_helper = actions.add_parser("resume-helper", help="admit one saved helper response (no proof)")
    prove_local = actions.add_parser("prove-local", help="M1: prove local H under certified C, retry Q")
    prove_provider = actions.add_parser("prove-provider", help="M1: prove provider H alone, retry the C")
    resume_provider = actions.add_parser("resume-provider", help="M1: import or refine the parked provider C")
    resume_local = actions.add_parser("resume-local", help="M1: hand a local retry CEX back to the core")
    request = actions.add_parser("request", help="print the pending request (read-only)")
    status = actions.add_parser("status", help="print the durable record (read-only)")
    audit_parser = actions.add_parser("audit", help="revalidate a certified final proof (no native call)")
    gate_parser = actions.add_parser("blocking-gate", help="recomputed gate verdict of one helper candidate "
                                                           "(no native call)")
    gate_parser.add_argument("--candidate", required=True)
    gate_parser.add_argument("--expression", help="must equal the admitted candidate text")
    # Defaults are the helper-free baselines; helper use needs an explicit arm.
    full.add_argument("--arm", choices=("B0", "BH", "M2"), default="B0")
    start.add_argument("--arm", choices=("BC", "M1", "M2"), default="BC")
    for command in (full, start):
        command.add_argument("--target", required=True, choices=(*ORIGINAL_TARGETS, "H"))
        command.add_argument("--h-expression")
        command.add_argument("--h-origin")
        command.add_argument("--h-from", type=Path, help="full-context CTI job holding the generated H")
        command.add_argument("--h-id", help="admitted helper candidate id in that job")
        command.add_argument("--route", required=True, choices=ROUTES)
    for command in (full, start, cti):
        command.add_argument("--time-limit", type=float, default=20.0)
        command.add_argument("--jobs", type=int, default=1)
    for command in (full, start, resume, cti, resume_helper, prove_local, prove_provider, resume_provider,
                    resume_local):
        command.add_argument("--timeout", type=float, default=120.0)
        command.add_argument("--workspace-root")
    full.add_argument("--assume-h-job", type=Path, action="append")
    start.add_argument("--max-rounds", type=int, default=3)
    start.add_argument("--direct-h-job", type=Path,
                       help="natural M2 only: the natively pending direct attempt of the same H")
    cti.add_argument("--after-job", type=Path, required=True)
    cti.add_argument("--contract-id", help="M1 provider diagnostic on an accepted, directly certified C")
    resume_provider.add_argument("--provider-job", type=Path, help="omit to refine the parked C unhelped")
    resume_local.add_argument("--local-job", type=Path, required=True)
    for command in (resume, resume_helper):
        command.add_argument("--response", type=Path, required=True)
        command.add_argument("--request-sha256", required=True)
        command.add_argument("--response-origin", required=True)
    for command in (full, start, resume, cti, resume_helper, prove_local, prove_provider, resume_provider,
                    resume_local, request, status, audit_parser, gate_parser):
        command.add_argument("--job", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.action == "audit":
            output = audit(args.job)
        elif args.action == "blocking-gate":
            output = blocking_gate(args.job, args.candidate, args.expression)
        elif args.action in ("request", "status"):
            output = report(args.job)
            if args.action == "request":
                output = {"pending_request": output["pending_request"], "phase": output["phase"]}
        else:
            if not args.job.is_absolute():
                raise Refused("Use an absolute job directory")
            args.job.parent.mkdir(parents=True, exist_ok=True)
            lock_path = args.job.parent / f".{args.job.name}.lock"
            with lock_path.open("a") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                handler = {"full": command_full, "start": command_start, "resume": command_resume,
                           "cti": command_cti, "resume-helper": command_resume_helper,
                           "prove-local": command_prove_local, "prove-provider": command_prove_provider,
                           "resume-provider": command_resume_provider, "resume-local": command_resume_local}
                handler[args.action](args, launcher)
            output = report(args.job)
    except (OSError, ValueError) as error:
        parser.exit(1, f"Hierarchy pilot refused: {error}\n")
    print(json.dumps(output, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
