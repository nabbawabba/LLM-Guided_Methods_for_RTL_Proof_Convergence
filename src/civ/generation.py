"""Transport-neutral generation of unproved single-cycle helper candidates."""

from dataclasses import asdict, dataclass
import hashlib
import json
import math
import os
from pathlib import Path
import re
import signal
import subprocess
from tempfile import TemporaryDirectory
import time
from typing import Any, Mapping, Optional, Sequence


HELPER_CANDIDATES = "helper_candidates"
CONTRACT_CANDIDATES = "contract_candidates"
CANDIDATE_PREFIXES = {HELPER_CANDIDATES: "h_", CONTRACT_CANDIDATES: "c_"}
CONTRACT_PORTS = ("left", "right")
# Built exactly like the native interface admission in structural_transfer.expression,
# so a response accepted here cannot be rejected by that grammar or the reverse.
CONTRACT_ATOM = r"!?(?:" + "|".join(sorted(CONTRACT_PORTS)) + r")"
CONTRACT_EXPRESSION = re.compile(
    rf"{CONTRACT_ATOM}(?: (?:==|!=|&&|\|\|) {CONTRACT_ATOM})?", flags=re.ASCII,
)
CONTRACT_SIGNAL = re.compile("|".join(sorted(CONTRACT_PORTS)))
SIGNAL = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(?:\[[0-9]+\])?(?:\.[A-Za-z_][A-Za-z0-9_]*(?:\[[0-9]+\])?)*")
EXPRESSION = re.compile(r"[A-Za-z0-9_.' \t()[\]:?~!&|^+*/%<>=-]+")
RESERVED = re.compile(
    r"\b(?:assert|assume|cover|restrict|expect|bind|initial|always(?:_comb|_ff|_latch)?|"
    r"begin|end|module|endmodule|function|endfunction|task|endtask|"
    r"property|endproperty|sequence|endsequence|disable|force|release)\b"
)
FORBIDDEN_TOKENS = ("//", "/*", "*/", "(*", "*)", "|->", "|=>", "++", "--")
CALL = re.compile(r"[A-Za-z_][A-Za-z0-9_.]*\s*\(")
ASSIGNMENT = re.compile(r"(?<![=!<>])=(?!=)")


def json_bytes(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False) + "\n").encode()


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def candidate_prefix(task: Any) -> str:
    """Return the required ID prefix, refusing any task this pilot does not support."""
    if not isinstance(task, str) or task not in CANDIDATE_PREFIXES:
        raise ValueError(f"Unsupported candidate task: {task!r}")
    return CANDIDATE_PREFIXES[task]


# --- typed vector contract dialect ---------------------------------------------
# One explicitly request-selected contract dialect for a grouped vector interface.
# Without the `context.contract_dialect` discriminator a contract request keeps the
# historical one-bit left/right grammar above, byte for byte. Nothing here is a
# proof admission: the owning native flow re-admits every candidate under its own
# audited vocabulary before any query, and these checks only keep an answer the
# tool could never elaborate from reaching it.
VECTOR_DIALECT = "vector_interface_v1"
CONTRACT_DIALECTS = (VECTOR_DIALECT,)
VECTOR_NAMESPACE = "provider_group_interface_names"
VECTOR_SIGNAL_REQUIRED = ("name", "width", "signedness", "kind", "cut_boundary_net")
VECTOR_SIGNAL_OPTIONAL = ("cut_instance",)
VECTOR_SIGNEDNESS = ("unsigned",)
VECTOR_OPERATORS = ("&&", "||", "==", "!=", ">>", "<<", "^", "&", "|", "~", "!")
VECTOR_LITERAL_BASES = {"h": 16, "b": 2}
MAX_VECTOR_EXPRESSION = 220
# Large enough for the SERV decoder's whole 46-port non-clock interface.
MAX_VECTOR_SIGNALS = 64
MAX_VECTOR_WIDTH = 256
INTERFACE_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*", flags=re.ASCII)
# Contract shapes a vector request may opt into with `context.contract_shapes`.
# Without that field only single-cycle expressions exist, exactly as before.
SINGLE_CYCLE_SHAPE = "single_cycle"
HOLD_SHAPE = "hold_v1"
CAPTURE_SHAPE = "capture_v1"
# prev_v1 (opt-in): `(<P>) |=> (<Q>)`, P and Q each one single-cycle vector expression over
# declared interface ports (inputs or outputs). P is read at cycle t, Q at t+1 >= 1.
PREV_SHAPE = "prev_v1"
# hist_v1 (opt-in, only through a request that lists it): one single-cycle vector expression over
# declared interface ports in which an operand may also be `$past(<A>, <N>)`, with <A> one single-cycle
# vector expression over declared ports (no $past inside) and <N> a decimal 1..MAX_HIST_DEPTH. See
# hist_v1_shape for the exact grammar and the convention before cycle 0.
HIST_SHAPE = "hist_v1"
CONTRACT_SHAPES = (SINGLE_CYCLE_SHAPE, HOLD_SHAPE, CAPTURE_SHAPE, PREV_SHAPE, HIST_SHAPE)
# Only the whitelisted hold_v1 template may be this long (a whole-interface hold
# over tens of outputs); single-cycle expressions keep MAX_VECTOR_EXPRESSION.
MAX_HOLD_EXPRESSION = 4000
# capture_v1: the same whole-template limit; each $past argument is one
# single-cycle vector expression and keeps that grammar's own limit.
MAX_CAPTURE_EXPRESSION = MAX_HOLD_EXPRESSION
MAX_CAPTURE_ARGUMENT = MAX_VECTOR_EXPRESSION
# prev_v1: each side keeps the single-cycle limit; the whole text adds only `( ) |=> ( )`.
MAX_PREV_PART = MAX_VECTOR_EXPRESSION
MAX_PREV_EXPRESSION = 2 * MAX_PREV_PART + 16
# hist_v1: the whole text, each $past argument (the single-cycle limit), the depth and the term count.
MAX_HIST_EXPRESSION = 400
MAX_HIST_ARGUMENT = MAX_VECTOR_EXPRESSION
MAX_HIST_DEPTH = 3
MAX_HIST_PASTS = 16
# The interface kinds that carry a port direction, used only by hold_v1.
VECTOR_KIND_DIRECTIONS = {"cut_instance_input": "input", "cut_instance_output": "output"}
# Sized literals and bare shift amounts are matched broadly here and then checked
# against the declared widths, so a refusal can say which rule failed.
VECTOR_TOKEN = re.compile(
    r"(?P<space>[ \t]+)"
    r"|(?P<paren>[()])"
    r"|(?P<operator>&&|\|\||==|!=|>>|<<|\^|&|\||~|!)"
    r"|(?P<sized>[0-9]+'[A-Za-z][0-9A-Za-z]*)"
    r"|(?P<number>[0-9]+(?![0-9']))"
    r"|(?P<name>[A-Za-z_][A-Za-z0-9_]*)",
    flags=re.ASCII,
)


@dataclass(frozen=True)
class VectorInterface:
    """The declared provider-group interface one vector contract may reference."""

    dialect: str
    namespace: str
    elaborated_group_top: str
    cut_host_top: str
    signals: tuple[tuple[str, int], ...]
    fingerprint: str
    kinds: tuple[tuple[str, str], ...] = ()

    @property
    def names(self) -> tuple[str, ...]:
        return tuple(name for name, _ in self.signals)

    def ports(self) -> dict[str, tuple[int, Optional[str]]]:
        """name -> (width, "input"/"output" or None), for hold_v1_shape."""
        kinds = dict(self.kinds)
        return {name: (width, VECTOR_KIND_DIRECTIONS.get(kinds.get(name)))
                for name, width in self.signals}

    @property
    def widths(self) -> tuple[int, ...]:
        return tuple(sorted({width for _, width in self.signals}))

    @property
    def max_shift(self) -> int:
        return max(width for _, width in self.signals) - 1


def vector_signal(entry: Any) -> tuple[str, int]:
    """Validate one declared interface signal and return its name and width."""
    if (
        not isinstance(entry, dict)
        or set(VECTOR_SIGNAL_REQUIRED) - entry.keys()
        or entry.keys() - set(VECTOR_SIGNAL_REQUIRED) - set(VECTOR_SIGNAL_OPTIONAL)
    ):
        raise ValueError(
            "Each declared contract signal needs exactly "
            + ", ".join(VECTOR_SIGNAL_REQUIRED) + ", optionally with cut_instance"
        )
    name, width = entry["name"], entry["width"]
    if not isinstance(name, str) or INTERFACE_NAME.fullmatch(name) is None:
        raise ValueError("A declared contract signal must be a plain interface name")
    if type(width) is not int or not 1 <= width <= MAX_VECTOR_WIDTH:
        raise ValueError(
            f"Declared width for {name} must be a positive integer up to {MAX_VECTOR_WIDTH}"
        )
    if entry["signedness"] not in VECTOR_SIGNEDNESS:
        raise ValueError(f"Declared signedness for {name} is unsupported interface metadata")
    for key in ("kind", "cut_boundary_net", *(("cut_instance",) if "cut_instance" in entry else ())):
        if not isinstance(entry[key], str) or not entry[key].strip():
            raise ValueError(f"Declared {key} for {name} must be nonempty text")
    return name, width


def vector_interface(interface: Any) -> VectorInterface:
    """Validate the declared interface metadata of one vector contract request."""
    required = {"namespace", "elaborated_group_top", "cut_host_top", "signals"}
    if not isinstance(interface, dict) or not required <= interface.keys():
        raise ValueError(f"A vector contract interface needs {sorted(required)}")
    if interface["namespace"] != VECTOR_NAMESPACE:
        raise ValueError(f"A vector contract interface must declare the {VECTOR_NAMESPACE} namespace")
    for key in ("elaborated_group_top", "cut_host_top"):
        if not isinstance(interface[key], str) or not interface[key].strip():
            raise ValueError(f"A vector contract interface needs nonempty {key}")
    signals = interface["signals"]
    if not isinstance(signals, list) or not 1 <= len(signals) <= MAX_VECTOR_SIGNALS:
        raise ValueError(f"A vector contract interface declares 1 to {MAX_VECTOR_SIGNALS} signals")
    declared = tuple(vector_signal(entry) for entry in signals)
    if len({name for name, _ in declared}) != len(declared):
        raise ValueError("Declared contract signal names must be unique")
    return VectorInterface(
        VECTOR_DIALECT, VECTOR_NAMESPACE, interface["elaborated_group_top"],
        interface["cut_host_top"], declared, digest(json_bytes(interface)),
        tuple((entry["name"], entry["kind"]) for entry in signals),
    )


def vector_literal(text: str, interface: VectorInterface) -> str:
    """Admit one sized literal whose width is declared and whose value fits it."""
    width, _, digits = text.partition("'")
    base = digits[:1].lower()
    if base not in VECTOR_LITERAL_BASES or not digits[1:]:
        raise ValueError(f"Unsupported contract literal base in {text}")
    if int(width) not in interface.widths:
        raise ValueError(f"Literal {text} does not use a declared interface width")
    try:
        value = int(digits[1:], VECTOR_LITERAL_BASES[base])
    except ValueError as exc:
        raise ValueError(f"Literal {text} is not a valid base-{base} constant") from exc
    if value >> int(width):
        raise ValueError(f"Literal {text} does not fit its declared width")
    return text


def vector_tokens(expression: Any, interface: VectorInterface,
                  limit: int = MAX_VECTOR_EXPRESSION) -> tuple[str, ...]:
    """Tokenize one single-cycle contract over the declared vector interface.

    This is the transport-side filter, built to accept the dialect the owning
    native flow admits. It claims no general SystemVerilog support and is not
    that flow's final admission. `limit` is raised only for a hist_v1 skeleton.
    """
    if not isinstance(expression, str) or not expression.strip():
        raise ValueError("A contract expression must be nonempty text")
    if len(expression) > limit:
        raise ValueError(
            f"A contract expression must stay within {limit} characters"
        )
    if (
        EXPRESSION.fullmatch(expression) is None or RESERVED.search(expression)
        or CALL.search(expression) or ASSIGNMENT.search(expression)
        or any(token in expression for token in FORBIDDEN_TOKENS)
    ):
        raise ValueError("Expression is outside the shared single-cycle generation grammar")
    tokens = []
    depth = 0
    position = 0
    while position < len(expression):
        match = VECTOR_TOKEN.match(expression, position)
        if match is None:
            raise ValueError(f"Unsupported contract token at offset {position}")
        position = match.end()
        text, kind = match.group(), match.lastgroup
        if kind == "space":
            continue
        if kind == "name" and text not in interface.names:
            raise ValueError(f"Signal {text} is outside the declared contract interface")
        if kind == "sized":
            vector_literal(text, interface)
        if kind == "number" and not 1 <= int(text) <= interface.max_shift:
            raise ValueError(f"Shift amount {text} is outside the declared interface widths")
        if kind == "paren":
            depth += 1 if text == "(" else -1
            if depth < 0:
                raise ValueError("Unbalanced parentheses in the contract expression")
        tokens.append(text)
    if depth:
        raise ValueError("Unbalanced parentheses in the contract expression")
    if not tokens:
        raise ValueError("Empty contract expression")
    return tuple(tokens)


def request_record(request: "GenerationRequest") -> Optional[dict]:
    """Read one request payload as a CIV request object, or None when unreadable."""
    try:
        record = json.loads(request.payload.decode("utf-8"), object_pairs_hook=unique_object)
    except (UnicodeDecodeError, ValueError):
        return None
    if not isinstance(record, dict) or not isinstance(record.get("context"), dict):
        return None
    return record


def contract_dialect(request: "GenerationRequest") -> Optional[VectorInterface]:
    """Return the validated vector interface this request selected, or None.

    The discriminator is explicit. Without it a contract request keeps the
    historical scalar grammar; an unknown or malformed dialect is refused rather
    than quietly falling back to that grammar, and only a contract task may
    select one.
    """
    record = request_record(request)
    context = {} if record is None else record["context"]
    if "contract_dialect" not in context:
        return None
    declared = context["contract_dialect"]
    if request.task != CONTRACT_CANDIDATES:
        raise ValueError("Only a contract request may declare a contract dialect")
    if declared not in CONTRACT_DIALECTS:
        raise ValueError(f"Unsupported contract dialect: {declared!r}")
    if record.get("task") != request.task:
        raise ValueError("Request task differs from its payload task")
    if "contract_interface" not in context:
        raise ValueError("A vector contract request must declare contract_interface")
    return vector_interface(context["contract_interface"])


def contract_shapes(request: "GenerationRequest") -> tuple[str, ...]:
    """The contract shapes this request opted into; single-cycle only by default.

    `context.contract_shapes` is read only for a vector contract request, must list
    single_cycle and may add hold_v1 and/or capture_v1. Any other value or placement
    is refused.
    """
    record = request_record(request)
    context = {} if record is None else record["context"]
    if "contract_shapes" not in context:
        return (SINGLE_CYCLE_SHAPE,)
    if contract_dialect(request) is None:
        raise ValueError("contract_shapes needs the vector contract dialect")
    shapes = context["contract_shapes"]
    if (not isinstance(shapes, list) or not all(isinstance(shape, str) for shape in shapes)
            or SINGLE_CYCLE_SHAPE not in shapes
            or len(set(shapes)) != len(shapes) or set(shapes) - set(CONTRACT_SHAPES)):
        raise ValueError(f"contract_shapes must list {SINGLE_CYCLE_SHAPE} and may add {HOLD_SHAPE}, "
                         f"{CAPTURE_SHAPE} and/or {PREV_SHAPE}")
    return tuple(shapes)


# hold_v1: `(E == 1'bV) |=> (P == $past(P) && ...)`, nothing else. E is a one-bit
# input and every P a whole output port of the declared interface. The antecedent
# reads only the current cycle and $past is read one cycle later, so no cycle-0
# $past and no reset or first-sample guard is involved. Whitespace is free; the
# text itself is never rewritten.
HOLD_TOKEN = re.compile(
    r"(?P<space>[ \t]+)"
    r"|(?P<op>\|=>|==|&&|[()])"
    r"|(?P<past>\$past(?![A-Za-z0-9_$]))"
    r"|(?P<bit>1'b[01](?![0-9A-Za-z_']))"
    r"|(?P<name>[A-Za-z_][A-Za-z0-9_]*)",
    flags=re.ASCII,
)


def hold_v1_shape(expression: Any, ports: Mapping[str, tuple[int, Optional[str]]]) -> Optional[tuple]:
    """Match the hold_v1 template exactly: (enable, value, outputs), or None.

    None means the text is not this template, so the caller's existing grammar
    decides. Text that is the template but names a port wrongly is refused here.
    `ports` maps each declared non-clock name to (width, "input"/"output"/None).
    """
    if not isinstance(expression, str):
        return None
    found, position = [], 0
    while position < len(expression):
        match = HOLD_TOKEN.match(expression, position)
        if match is None:
            return None
        position = match.end()
        if match.lastgroup != "space":
            found.append((match.lastgroup, match.group()))
    kinds = [kind if kind in ("name", "bit", "past") else text for kind, text in found]
    head = ["(", "name", "==", "bit", ")", "|=>", "("]
    conjunct = ["name", "==", "past", "(", "name", ")"]
    body = kinds[len(head):-1]
    if (kinds[:len(head)] != head or kinds[-1:] != [")"] or (len(body) + 1) % 7
            or any(body[i:i + 6] != conjunct or body[i + 6:i + 7] not in ([], ["&&"])
                   for i in range(0, len(body), 7))
            or body[-1:] == ["&&"]):
        return None
    if len(expression) > MAX_HOLD_EXPRESSION:
        raise ValueError(f"A hold_v1 contract must stay within {MAX_HOLD_EXPRESSION} characters")
    enable, value = found[1][1], int(found[3][1][-1])
    if ports.get(enable, (None, None)) != (1, "input"):
        raise ValueError(f"hold_v1 enable {enable} must be a declared one-bit interface input")
    outputs = []
    for start in range(len(head), len(found) - 1, 7):
        held, past = found[start][1], found[start + 4][1]
        if held != past:
            raise ValueError(f"hold_v1 compares {held} with $past({past}); both must name one port")
        if ports.get(held, (None, None))[1] != "output":
            raise ValueError(f"hold_v1 holds {held}, which is not a declared interface output")
        if held in outputs:
            raise ValueError(f"hold_v1 holds {held} twice")
        outputs.append(held)
    return enable, value, tuple(outputs)


# capture_v1: `(E == 1'bV) |=> (P1 == $past(G1) && ... && Pk == $past(Gk))`, nothing
# else. E is a one-bit non-clock input, each P a distinct whole output, and each G
# one single-cycle vector expression over declared inputs only (E may appear). The
# matcher fixes only that outer structure; each G is returned as its exact source
# text for the caller's existing single-cycle validator, and parentheses or `&&`
# inside a G stay inside it. Like hold_v1: the antecedent reads cycle t, every
# comparison and $past read t+1 >= 1, and there is no reset or first-sample guard.
CAPTURE_TOKEN = re.compile(
    r"(?P<space>[ \t]+)"
    r"|(?P<implies>\|=>)"
    r"|(?P<operator>&&|\|\||==|!=|>>|<<|[~!&|^])"
    r"|(?P<paren>[()])"
    r"|(?P<past>\$past(?![A-Za-z0-9_$]))"
    r"|(?P<sized>[0-9]+'[A-Za-z][0-9A-Za-z]*)"
    r"|(?P<number>[0-9]+(?![0-9'A-Za-z_]))"
    r"|(?P<name>[A-Za-z_][A-Za-z0-9_]*)",
    flags=re.ASCII,
)
ENABLE_VALUE = re.compile(r"1'b[01]", flags=re.ASCII)


def capture_tokens(expression: str) -> Optional[list]:
    """(kind, text, start, end) per token, or None if any character is outside the lexicon."""
    found, position = [], 0
    while position < len(expression):
        match = CAPTURE_TOKEN.match(expression, position)
        if match is None:
            return None
        if match.lastgroup != "space":
            found.append((match.lastgroup, match.group(), match.start(), match.end()))
        position = match.end()
    return found


def capture_v1_shape(expression: Any, ports: Mapping[str, tuple[int, Optional[str]]]) -> Optional[tuple]:
    """Match the capture_v1 template exactly: (enable, value, ((output, argument), ...)), or None.

    None means the text is not this template (including the pure hold_v1 form, where
    every $past argument is its own output), so the caller's other grammars decide.
    Text that is the template but breaks a port, nesting or length rule is refused
    here. `ports` maps each declared non-clock name to (width, "input"/"output"/None).
    Each returned argument is the exact text between its `$past(` and `)`.
    """
    if not isinstance(expression, str):
        return None
    tokens = capture_tokens(expression)
    if tokens is None or len(tokens) < 12:
        return None
    text = [token[1] for token in tokens]
    if (text[0] != "(" or tokens[1][0] != "name" or text[2] != "==" or tokens[3][0] != "sized"
            or ENABLE_VALUE.fullmatch(text[3]) is None or text[4:7] != [")", "|=>", "("]):
        return None
    pairs, index = [], 7
    while True:
        if (index + 4 > len(tokens) or tokens[index][0] != "name" or text[index + 1] != "=="
                or tokens[index + 2][0] != "past" or text[index + 3] != "("):
            return None
        depth, close = 1, index + 4
        while close < len(tokens):
            depth += {"(": 1, ")": -1}.get(text[close], 0)
            if depth == 0:
                break
            close += 1
        if depth:
            return None
        inner = tokens[index + 4:close]
        argument = expression[tokens[index + 3][3]:tokens[close][2]].strip()
        pairs.append((text[index], argument, inner))
        if close + 1 < len(tokens) and text[close + 1] == "&&":
            index = close + 2
            continue
        if close + 2 == len(tokens) and text[close + 1] == ")":
            break
        return None
    if all(len(inner) == 1 and inner[0][0] == "name" and inner[0][1] == output
           for output, _, inner in pairs):
        return None   # `P == $past(P)` throughout: the hold_v1 form, not a capture
    if len(expression) > MAX_CAPTURE_EXPRESSION:
        raise ValueError(f"A capture_v1 contract must stay within {MAX_CAPTURE_EXPRESSION} characters")
    enable, value = text[1], int(text[3][-1])
    if ports.get(enable, (None, None)) != (1, "input"):
        raise ValueError(f"capture_v1 enable {enable} must be a declared one-bit interface input")
    outputs = []
    for output, argument, inner in pairs:
        if ports.get(output, (None, None))[1] != "output":
            raise ValueError(f"capture_v1 compares {output}, which is not a declared interface output")
        if output in outputs:
            raise ValueError(f"capture_v1 compares {output} twice")
        outputs.append(output)
        if not inner:
            raise ValueError(f"capture_v1 $past argument for {output} is empty")
        if len(argument) > MAX_CAPTURE_ARGUMENT:
            raise ValueError(f"A capture_v1 $past argument must stay within {MAX_CAPTURE_ARGUMENT} characters")
        if any(kind == "past" for kind, *_ in inner):
            raise ValueError(f"capture_v1 $past argument for {output} nests $past")
        names = [token for kind, token, *_ in inner if kind == "name"]
        if not names:
            raise ValueError(f"capture_v1 $past argument for {output} reads no declared input")
        for name in names:
            if ports.get(name, (None, None))[1] != "input":
                raise ValueError(f"capture_v1 $past argument for {output} reads {name}, which is not "
                                 "a declared interface input")
    return enable, value, tuple((output, argument) for output, argument, _ in pairs)


def _closes(texts: Sequence[str], low: int, high: int) -> bool:
    """texts[low] is "(" and its matching ")" is exactly texts[high]."""
    if low >= high or texts[low] != "(" or texts[high] != ")":
        return False
    depth = 0
    for index in range(low, high + 1):
        depth += {"(": 1, ")": -1}.get(texts[index], 0)
        if depth == 0 and index != high:
            return False
    return depth == 0


def prev_v1_shape(expression: Any, ports: Mapping[str, tuple[int, Optional[str]]]) -> Optional[tuple]:
    """Match the prev_v1 template `(<P>) |=> (<Q>)` exactly: (antecedent, consequent) texts, or None.

    None means the text is not this template (no single top-level `|=>` between two parenthesized
    groups, or it uses `$past`, which belongs to hold_v1/capture_v1), so other grammars decide. Text
    that is the template but breaks a port or length rule is refused here. Each side is returned as
    its exact source text for the caller's unchanged single-cycle validator; both may name declared
    inputs and outputs (`ports` maps each declared non-clock name to (width, direction)).
    """
    if not isinstance(expression, str):
        return None
    tokens = capture_tokens(expression)
    if tokens is None or any(kind == "past" for kind, *_ in tokens):
        return None
    implies = [index for index, token in enumerate(tokens) if token[0] == "implies"]
    if len(implies) != 1:
        return None
    k, texts = implies[0], [token[1] for token in tokens]
    if not (_closes(texts, 0, k - 1) and _closes(texts, k + 1, len(tokens) - 1)):
        return None
    if len(expression) > MAX_PREV_EXPRESSION:
        raise ValueError(f"A prev_v1 contract must stay within {MAX_PREV_EXPRESSION} characters")
    sides = (expression[tokens[0][3]:tokens[k - 1][2]].strip(),
             expression[tokens[k + 1][3]:tokens[-1][2]].strip())
    for label, side, inner in (("antecedent", sides[0], tokens[1:k - 1]), ("consequent", sides[1], tokens[k + 2:-1])):
        if not side:
            raise ValueError(f"prev_v1 {label} is empty")
        if len(side) > MAX_PREV_PART:
            raise ValueError(f"A prev_v1 {label} must stay within {MAX_PREV_PART} characters")
        names = [token for kind, token, *_ in inner if kind == "name"]
        if not names:
            raise ValueError(f"prev_v1 {label} reads no declared interface port")
        for name in names:
            if name not in ports:
                raise ValueError(f"prev_v1 {label} reads {name}, which is not a declared interface port")
    return sides


# hist_v1 grammar (exact):
#   hist      := expr                        (at least one past-term, no `|=>`/`|->`, no other `$` name)
#   expr      := the single-cycle vector grammar (VECTOR_OPERATORS, parentheses, sized 'h/'b literals of a
#                declared width, bare shift amounts) over declared non-clock interface ports, in which any
#                operand may also be a past-term
#   past-term := `$past(` arg `,` N `)`      arg: one single-cycle vector expression over declared ports
#                                            (no past-term inside); N: one decimal digit 1..MAX_HIST_DEPTH
# Admission checks the skeleton (every past-term replaced by `(arg)`, which has the same width) and every
# arg with the unchanged single-cycle checks, so only port names, no internal names, no unbounded or other
# temporal operator can pass. Sampling: one clock; `$past(arg, N)` at cycle t is arg at cycle t-N. Before
# cycle 0 (t < N) the value is the tool's own: Jasper leaves it unconstrained (free) under `reset -init_state`,
# measured natively (stage-v probe-past: with `a == 0` assumed, `$past(a,1..3)` is covered at cycle 0). The
# provider (assert: must hold for every such value), the consumer and the gate (assume / cover: some value)
# all use this one convention, so the property is placed from cycle 0 everywhere, with no extra guard.
HIST_TOKEN = re.compile(
    r"(?P<space>[ \t]+)"
    r"|(?P<operator>&&|\|\||==|!=|>>|<<|[~!&|^])"
    r"|(?P<paren>[()])"
    r"|(?P<comma>,)"
    r"|(?P<past>\$past(?![A-Za-z0-9_$]))"
    r"|(?P<sized>[0-9]+'[A-Za-z][0-9A-Za-z]*)"
    r"|(?P<number>[0-9]+(?![0-9'A-Za-z_]))"
    r"|(?P<name>[A-Za-z_][A-Za-z0-9_]*)",
    flags=re.ASCII,
)


def hist_tokens(expression: str) -> Optional[list]:
    """(kind, text, start, end) per hist_v1 token, or None if any character is outside its lexicon."""
    found, position = [], 0
    while position < len(expression):
        match = HIST_TOKEN.match(expression, position)
        if match is None:
            return None
        if match.lastgroup != "space":
            found.append((match.lastgroup, match.group(), match.start(), match.end()))
        position = match.end()
    return found


def hist_v1_shape(expression: Any, ports: Mapping[str, tuple[int, Optional[str]]]) -> Optional[tuple]:
    """Match hist_v1: (skeleton, ((argument, depth), ...), depth, names), or None.

    None means the text is not this template (no `$past`, an implication, or a character outside the
    lexicon), so the other grammars decide. Text that is the template but breaks a rule (depth, nesting,
    a name that is not a declared non-clock port, lengths, term count) is refused here. `skeleton` is the
    text with each past-term replaced by `(argument)`; it and every argument go to the caller's unchanged
    single-cycle validator.
    """
    if not isinstance(expression, str) or "$past" not in expression:
        return None
    tokens = hist_tokens(expression)
    if tokens is None or not any(kind == "past" for kind, *_ in tokens):
        return None
    if len(expression) > MAX_HIST_EXPRESSION:
        raise ValueError(f"A hist_v1 contract must stay within {MAX_HIST_EXPRESSION} characters")
    pieces, pasts, names, index = [], [], [], 0
    while index < len(tokens):
        kind, text, start, end = tokens[index]
        if kind == "comma":
            raise ValueError("hist_v1: a comma may appear only inside $past(<argument>, <N>)")
        if kind != "past":
            if kind == "name":
                names.append(text)
            pieces.append(text)
            index += 1
            continue
        if index + 1 >= len(tokens) or tokens[index + 1][1] != "(":
            raise ValueError("hist_v1: $past must be followed by (<argument>, <N>)")
        depth, close = 0, None
        for j in range(index + 1, len(tokens)):
            depth += {"(": 1, ")": -1}.get(tokens[j][1], 0) if tokens[j][0] == "paren" else 0
            if depth == 0:
                close = j
                break
        if close is None:
            raise ValueError("hist_v1: unbalanced $past(...)")
        inner = tokens[index + 2:close]
        if any(token[0] == "past" for token in inner):
            raise ValueError("hist_v1: a $past argument may not contain $past")
        commas = [j for j, token in enumerate(inner) if token[0] == "comma"]
        if len(commas) != 1 or commas[0] != len(inner) - 2 or inner[-1][0] != "number":
            raise ValueError("hist_v1: write each history term as $past(<argument>, <N>) with N a decimal")
        count = int(inner[-1][1])
        if not 1 <= count <= MAX_HIST_DEPTH:
            raise ValueError(f"hist_v1: $past depth must be 1..{MAX_HIST_DEPTH}, not {count}")
        argument_tokens = inner[:-2]
        if not argument_tokens:
            raise ValueError("hist_v1: empty $past argument")
        if any(token[0] in ("past", "comma") for token in argument_tokens):
            raise ValueError("hist_v1: a $past argument may not contain $past")
        argument = expression[argument_tokens[0][2]:argument_tokens[-1][3]].strip()
        if len(argument) > MAX_HIST_ARGUMENT:
            raise ValueError(f"A hist_v1 $past argument must stay within {MAX_HIST_ARGUMENT} characters")
        names.extend(token[1] for token in argument_tokens if token[0] == "name")
        pasts.append((argument, count))
        pieces.append("(" + argument + ")")
        index = close + 1
    if len(pasts) > MAX_HIST_PASTS:
        raise ValueError(f"A hist_v1 contract may hold at most {MAX_HIST_PASTS} $past terms")
    for name in names:
        if name not in ports:
            raise ValueError(f"hist_v1 reads {name}, which is not a declared interface port")
    skeleton = " ".join(pieces)
    return skeleton, tuple(pasts), max(count for _, count in pasts), tuple(dict.fromkeys(names))


def hist_rebind(text: str, mapping: Mapping[str, str]) -> str:
    """Replace each name token of an admitted hist_v1 text by its mapping; all else verbatim."""
    tokens = hist_tokens(text)
    if tokens is None:
        raise ValueError("Text is outside the hist_v1 lexicon")
    out, position = [], 0
    for kind, token, start, end in tokens:
        if kind == "name":
            if token not in mapping:
                raise ValueError(f"{token} has no binding")
            out.append(text[position:start] + mapping[token])
            position = end
    return "".join(out) + text[position:]


def capture_argument_names(argument: str) -> tuple[str, ...]:
    """The distinct names one matched $past argument reads, in first-use order."""
    tokens = capture_tokens(argument) or []
    return tuple(dict.fromkeys(token for kind, token, *_ in tokens if kind == "name"))


def rebind_names(text: str, mapping: Mapping[str, str]) -> str:
    """Replace each name token of a matched template piece by its mapping; all else verbatim."""
    tokens = capture_tokens(text)
    if tokens is None:
        raise ValueError("Text is outside the template lexicon")
    out, position = [], 0
    for kind, token, start, end in tokens:
        if kind == "name":
            if token not in mapping:
                raise ValueError(f"{token} has no binding")
            out.append(text[position:start] + mapping[token])
            position = end
    return "".join(out) + text[position:]


def contract_template(expression: Any, ports: Mapping[str, tuple[int, Optional[str]]],
                      shapes: Sequence[str]) -> tuple[Optional[str], Optional[tuple]]:
    """(shape, match) of an opted-in history template, or (None, None) for anything else.

    Without capture_v1 in `shapes` this is exactly the earlier hold_v1 path. With it,
    capture is tried first: the capture matcher yields the pure hold form back as
    None, so a hold text still reaches the hold matcher, and no text is both.
    """
    if CAPTURE_SHAPE in shapes:
        found = capture_v1_shape(expression, ports)
        if found is not None:
            return CAPTURE_SHAPE, found
    if HOLD_SHAPE in shapes:
        found = hold_v1_shape(expression, ports)
        if found is not None:
            return HOLD_SHAPE, found
    if PREV_SHAPE in shapes:   # never overlaps: prev_v1 has no $past, hold/capture always do
        found = prev_v1_shape(expression, ports)
        if found is not None:
            return PREV_SHAPE, found
    if HIST_SHAPE in shapes:   # never overlaps: hist_v1 has $past and no `|=>`; the others are refused above
        found = hist_v1_shape(expression, ports)
        if found is not None:
            return HIST_SHAPE, found
    return None, None


@dataclass(frozen=True)
class GenerationRequest:
    """The exact bytes sent to the provider, detached from caller-owned objects."""

    payload: bytes
    max_candidates: int
    task: str = HELPER_CANDIDATES

    @classmethod
    def create(
        cls,
        *,
        instructions: str,
        context: Mapping[str, Any],
        max_candidates: int = 3,
        task: str = HELPER_CANDIDATES,
    ) -> "GenerationRequest":
        candidate_prefix(task)
        if type(max_candidates) is not int or max_candidates < 1:
            raise ValueError("max_candidates must be a positive integer")
        required = {"sources", "target", "environment", "clock", "reset", "trace"}
        if not required <= context.keys():
            raise ValueError(f"Missing proof context fields: {sorted(required - context.keys())}")
        if not isinstance(instructions, str) or not instructions.strip():
            raise ValueError("instructions must be nonempty text")
        return cls(json_bytes({
            "schema_version": 1,
            "task": task,
            "instructions": instructions,
            "max_candidates": max_candidates,
            "context": dict(context),
        }), max_candidates, task)


@dataclass(frozen=True)
class Candidate:
    id: str
    expression: str
    rationale: str
    signals: tuple[str, ...]


@dataclass(frozen=True)
class GenerationResult:
    request: GenerationRequest
    stdout: bytes
    backend_id: str
    elapsed_seconds: float
    outcome: str
    candidates: tuple[Candidate, ...] = ()
    stderr: bytes = b""
    model_id: Optional[str] = None
    usage: tuple[tuple[str, int], ...] = ()
    reported_backend_id: Optional[str] = None
    returncode: Optional[int] = None
    error: Optional[str] = None

    def write_evidence(self, directory: Path) -> None:
        """Write exact request and response bytes into a fresh evidence directory."""
        directory.mkdir(parents=True, exist_ok=False)
        (directory / "request.json").write_bytes(self.request.payload)
        (directory / "response.raw").write_bytes(self.stdout)
        (directory / "stderr.raw").write_bytes(self.stderr)
        record = {
            "schema_version": 1,
            "outcome": self.outcome,
            "task": self.request.task,
            "backend_id": self.backend_id,
            "elapsed_seconds": self.elapsed_seconds,
            "request_sha256": digest(self.request.payload),
            "response_sha256": digest(self.stdout),
            "stderr_sha256": digest(self.stderr),
            "candidates": [asdict(candidate) for candidate in self.candidates],
        }
        for key in ("model_id", "reported_backend_id", "returncode", "error"):
            value = getattr(self, key)
            if value is not None:
                record[key] = value
        if self.usage:
            record["usage"] = dict(self.usage)
        (directory / "generation.json").write_bytes(json_bytes(record))


def unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    output = {}
    for key, value in pairs:
        if key in output:
            raise ValueError(f"Duplicate JSON key: {key}")
        output[key] = value
    return output


def parse_candidate(
    record: Any, *, task: str = HELPER_CANDIDATES,
    dialect: Optional[VectorInterface] = None,
    shapes: Sequence[str] = (SINGLE_CYCLE_SHAPE,),
) -> Candidate:
    prefix = candidate_prefix(task)
    if not isinstance(record, dict) or record.keys() != {"id", "expression", "rationale", "signals"}:
        raise ValueError("Each candidate must contain exactly id, expression, rationale, and signals")
    candidate_id, expression, rationale, signals = (
        record[key] for key in ("id", "expression", "rationale", "signals")
    )
    if not isinstance(candidate_id, str) or re.fullmatch(prefix + r"[A-Za-z0-9_]+", candidate_id) is None:
        raise ValueError(f"Candidate IDs must start with {prefix} and use ASCII letters, digits, or underscores")
    # Only an opted-in vector contract request may carry a whitelisted history
    # shape; its fixed `$past`/`|=>` tokens bypass nothing else.
    shape, found = None, None
    if task == CONTRACT_CANDIDATES and dialect is not None:
        shape, found = contract_template(expression, dialect.ports(), shapes)
    hold = found if shape == HOLD_SHAPE else None
    if shape == HIST_SHAPE:
        if not isinstance(rationale, str) or not rationale.strip():
            raise ValueError(f"Rationale for {candidate_id} must be nonempty text")
        skeleton, pasts, _, _ = found
        for argument, _ in pasts:
            vector_tokens(argument, dialect)   # the unchanged single-cycle vector grammar
        referenced = {token for token in vector_tokens(skeleton, dialect, MAX_HIST_EXPRESSION)
                      if token in dialect.names}
        if (not isinstance(signals, list) or not all(isinstance(name, str) for name in signals)
                or len(set(signals)) != len(signals) or set(signals) != referenced):
            raise ValueError(f"Contract {candidate_id} must list exactly the interface ports its hist_v1 "
                             "text reads in signals")
        return Candidate(candidate_id, expression, rationale, tuple(signals))
    if shape == PREV_SHAPE:
        if not isinstance(rationale, str) or not rationale.strip():
            raise ValueError(f"Rationale for {candidate_id} must be nonempty text")
        referenced = set()
        for side in found:
            referenced |= {token for token in vector_tokens(side, dialect) if token in dialect.names}
        if (not isinstance(signals, list) or not all(isinstance(name, str) for name in signals)
                or len(set(signals)) != len(signals) or set(signals) != referenced):
            raise ValueError(f"Contract {candidate_id} must list exactly the interface ports both prev_v1 "
                             "sides read in signals")
        return Candidate(candidate_id, expression, rationale, tuple(signals))
    if shape == CAPTURE_SHAPE:
        if not isinstance(rationale, str) or not rationale.strip():
            raise ValueError(f"Rationale for {candidate_id} must be nonempty text")
        enable, _, pairs = found
        referenced = {enable}
        for output, argument in pairs:
            vector_tokens(argument, dialect)   # the unchanged single-cycle vector grammar
            referenced |= {output, *capture_argument_names(argument)}
        if (not isinstance(signals, list) or not all(isinstance(name, str) for name in signals)
                or len(set(signals)) != len(signals) or set(signals) != referenced):
            raise ValueError(f"Contract {candidate_id} must list exactly the capture_v1 enable, outputs "
                             "and the inputs its $past arguments read in signals")
        return Candidate(candidate_id, expression, rationale, tuple(signals))
    if hold is not None:
        if not isinstance(rationale, str) or not rationale.strip():
            raise ValueError(f"Rationale for {candidate_id} must be nonempty text")
        if (not isinstance(signals, list) or not all(isinstance(name, str) for name in signals)
                or len(set(signals)) != len(signals)
                or set(signals) != {hold[0], *hold[2]}):
            raise ValueError(f"Contract {candidate_id} must list exactly the hold_v1 enable and "
                             "held outputs in signals")
        return Candidate(candidate_id, expression, rationale, tuple(signals))
    if (
        not isinstance(expression, str)
        or not expression.strip()
        or EXPRESSION.fullmatch(expression) is None
        or RESERVED.search(expression)
        or CALL.search(expression)
        or ASSIGNMENT.search(expression)
        or any(token in expression for token in FORBIDDEN_TOKENS)
    ):
        raise ValueError(f"Expression for {candidate_id} is outside the allowed single-cycle grammar")
    if not isinstance(rationale, str) or not rationale.strip():
        raise ValueError(f"Rationale for {candidate_id} must be nonempty text")
    if (
        not isinstance(signals, list)
        or not signals
        or any(not isinstance(name, str) or SIGNAL.fullmatch(name) is None for name in signals)
        or len(set(signals)) != len(signals)
    ):
        raise ValueError(f"Signals for {candidate_id} must be unique hierarchical names")
    if task == CONTRACT_CANDIDATES and dialect is None:
        if (
            CONTRACT_EXPRESSION.fullmatch(expression) is None
            or set(signals) != set(CONTRACT_SIGNAL.findall(expression))
        ):
            raise ValueError(
                f"Contract {candidate_id} must reference only the declared "
                + "/".join(CONTRACT_PORTS) + " ports"
            )
    elif task == CONTRACT_CANDIDATES:
        tokens = vector_tokens(expression, dialect)
        if set(signals) != {token for token in tokens if token in dialect.names}:
            raise ValueError(
                f"Contract {candidate_id} must list exactly the declared interface signals "
                "its expression references"
            )
    return Candidate(candidate_id, expression, rationale, tuple(signals))


def validate_response(request: GenerationRequest, stdout: bytes) -> dict[str, Any]:
    # An in-memory request can be relabeled without touching its payload bytes, so the
    # task and budget are rechecked here before any candidate is read.
    candidate_prefix(request.task)
    if type(request.max_candidates) is not int or request.max_candidates < 1:
        raise ValueError("max_candidates must be a positive integer")
    # The request's own declared dialect decides the contract grammar, before any
    # candidate is read, so a malformed dialect refuses even an empty batch.
    dialect = contract_dialect(request)
    shapes = contract_shapes(request)
    record = json.loads(stdout.decode("utf-8"), object_pairs_hook=unique_object)
    if (
        not isinstance(record, dict)
        or "candidates" not in record
        or record.keys() - {"candidates", "model_id", "backend_id", "usage"}
    ):
        raise ValueError("Response must contain candidates and only documented optional metadata")
    records = record["candidates"]
    if not isinstance(records, list) or len(records) > request.max_candidates:
        raise ValueError(f"Response must contain at most {request.max_candidates} candidates")
    candidates = tuple(
        parse_candidate(candidate, task=request.task, dialect=dialect, shapes=shapes)
        for candidate in records
    )
    if len({candidate.id for candidate in candidates}) != len(candidates):
        raise ValueError("Duplicate candidate IDs in response")
    metadata: dict[str, Any] = {"candidates": candidates}
    for key, target in (("model_id", "model_id"), ("backend_id", "reported_backend_id")):
        if key in record:
            value = record[key]
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{key} must be nonempty text")
            metadata[target] = value
    if "usage" in record:
        usage = record["usage"]
        if (
            not isinstance(usage, dict)
            or usage.keys() - {"input_tokens", "output_tokens", "total_tokens"}
            or any(type(count) is not int or count < 0 for count in usage.values())
        ):
            raise ValueError("Usage must contain only nonnegative integer token counts")
        metadata["usage"] = tuple(sorted(usage.items()))
    return metadata


def interpret(
    request: GenerationRequest, stdout: bytes, backend_id: str,
    elapsed: float, returncode: Optional[int] = None, *, stderr: bytes = b"",
) -> GenerationResult:
    try:
        metadata = validate_response(request, stdout)
    except (ValueError, RecursionError) as exc:
        return GenerationResult(
            request, stdout, backend_id, elapsed, "invalid_response",
            stderr=stderr, returncode=returncode, error=str(exc),
        )
    return GenerationResult(
        request, stdout, backend_id, elapsed, "generated",
        stderr=stderr, returncode=returncode, **metadata,
    )


@dataclass(frozen=True)
class FixtureProvider:
    """Replay a hand-written response through the same validation as a backend."""

    response: bytes

    def generate(self, request: GenerationRequest) -> GenerationResult:
        start = time.monotonic()
        return interpret(request, self.response, "offline-fixture", time.monotonic() - start)


class CommandProvider:
    """Run a trusted, configured local executable; untrusted inputs stay on stdin."""

    def __init__(self, argv: Sequence[str], *, backend_id: str, timeout: float):
        if isinstance(argv, str) or not argv or any(not isinstance(arg, str) for arg in argv):
            raise ValueError("argv must be a nonempty sequence of strings")
        if not isinstance(backend_id, str) or not backend_id.strip() or backend_id == "offline-fixture":
            raise ValueError("An external backend ID is required")
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("Generation timeout must be finite and positive")
        self.argv = tuple(argv)
        self.backend_id = backend_id
        self.timeout = timeout

    def generate(self, request: GenerationRequest) -> GenerationResult:
        start = time.monotonic()
        stdout = stderr = b""
        returncode = None
        timed_out = False
        try:
            # Files preserve partial output and avoid waiting on inherited pipes.
            with TemporaryDirectory(prefix="civ-generation-") as directory:
                path = Path(directory)
                request_path = path / "stdin"
                request_path.write_bytes(request.payload)
                stdout_path = path / "stdout"
                stderr_path = path / "stderr"
                try:
                    with request_path.open("rb") as stdin, \
                            stdout_path.open("wb") as output, stderr_path.open("wb") as errors:
                        proc = subprocess.Popen(
                            self.argv, cwd=directory, stdin=stdin, stdout=output,
                            stderr=errors, shell=False, start_new_session=True,
                        )
                        try:
                            proc.wait(timeout=self.timeout)
                        except subprocess.TimeoutExpired:
                            timed_out = True
                        finally:
                            # Also stop children that outlived a successful launcher.
                            self._stop(proc)
                            returncode = proc.returncode
                finally:
                    if stdout_path.exists():
                        stdout = stdout_path.read_bytes()
                    if stderr_path.exists():
                        stderr = stderr_path.read_bytes()
        except OSError as exc:
            return self._failure(
                request, stdout, stderr, start, "backend_error", returncode, str(exc)
            )
        if timed_out:
            return self._failure(
                request, stdout, stderr, start, "timeout", returncode,
                f"Generation exceeded {self.timeout:g} seconds",
            )
        if returncode != 0:
            return self._failure(
                request, stdout, stderr, start, "backend_error", returncode,
                f"Generation backend exited with status {returncode}",
            )
        return interpret(
            request, stdout, self.backend_id, time.monotonic() - start,
            returncode, stderr=stderr,
        )

    @staticmethod
    def _stop(proc: subprocess.Popen) -> None:
        try:
            # The provider starts a new session, so this group is dedicated to it.
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        proc.wait()

    def _failure(
        self, request: GenerationRequest, stdout: bytes, stderr: bytes, start: float,
        outcome: str, returncode: Optional[int], error: str,
    ) -> GenerationResult:
        return GenerationResult(
            request, stdout, self.backend_id, time.monotonic() - start, outcome,
            stderr=stderr, returncode=returncode, error=error,
        )
