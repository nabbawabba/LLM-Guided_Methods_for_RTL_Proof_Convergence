"""Finite-witness blocking checks: pure typed rendering and classification.

Does a candidate exclude the witness that drove it? One native context renders a
baseline cover of the witness and, beside it, one cover per candidate (and one
joint cover) that is the same sequence with the candidate's constraint added
inside the window. Nothing is assumed, so covers in the same context share no
peer assumption and no constraint reaches past the window.

This module renders Tcl text and classifies native cover records. It never
launches a tool, names no design and decides no validity: "blocked" is only
eligibility for an independent proof, and a false candidate may block.

Placement inside the window (frames 0..n-1, endpoint at n-1):
  contract, single-cycle     every frame 0..n-1
  contract, hold_v1          frames 1..n-1 as `($past(E) != V) || (P == $past(P) && ...)`
  contract, capture_v1       frames 1..n-1 as `($past(E) != V) || (P == $past(G) && ...)`:
                             for each in-window pair (j-1, j) the enable and G read frame
                             j-1 and P frame j; nothing at frame 0 and nothing past n-1
  contract, hist_v1          every frame 0..n-1, verbatim (host-bound). A `$past(A, N)` at frame
                             j < N reads before the window; on an initialized witness (frame 0 is
                             the reset cycle) that is before cycle 0, which Jasper leaves free in
                             the gate exactly as in the consumer's assume and the provider's
                             assert (generation.hist_v1_shape), so all three agree
  CTI hypothesis (e.g. P)    the adapter-declared induction prefix 0..prefix_frames-1
  helper (induction lemma)   exactly that same prefix; never the endpoint, and only
                             on a witness that declares a prefix

Trust boundary. Candidate text must already be admitted upstream by the existing
contract/helper grammar or the shared hold_v1 matcher, then host-bound by the
adapter. `_text` here only keeps text safe inside one Tcl brace pair; it is not a
grammar check. `Candidate.hold` paths are trusted adapter metadata; the record
binds the sequence actually rendered from them.
"""

from dataclasses import dataclass, field
import json
import re
from typing import Optional

from .generation import (CAPTURE_SHAPE, HIST_SHAPE, HOLD_SHAPE, PREV_SHAPE, capture_v1_shape, digest,
                         hist_rebind, hist_v1_shape, hold_v1_shape, prev_v1_shape, rebind_names)

SCOPES = ("initialized_cex", "uninitialized_cti")
ROLES = ("contract", "helper")
PATH = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*")
QUERY = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,47}")
RESERVED = {"BASE", "JOINT"}
# Adapter- and candidate-supplied text sits inside one Tcl brace pair.
UNSAFE = re.compile(r"[{}\\\r\n\";]")
TRIVIAL = {"1", "1'b1", "(1)", "(1'b1)", "true"}
MAX_TEXT = 4000
COVER_PREFIX = "CIV_BLK_"
NATIVE_TASK = "<embedded>"
VERDICTS = ("blocked", "not_blocked", "inconclusive", "inconclusive_context")


class Refused(ValueError):
    """Inputs this module will not render or classify."""


def _text(value, what, *, allow_empty=False):
    """Tcl-container safety only (one brace pair, one line); never grammar admission."""
    if value == "" and allow_empty:
        return value
    if (not isinstance(value, str) or not value.strip() or len(value) > MAX_TEXT
            or UNSAFE.search(value)):
        raise Refused(f"{what} must be nonempty single-line text without braces, quotes, "
                      f"backslashes or semicolons")
    return value


def _canonical(value, what):
    try:
        return json.dumps(value, sort_keys=True)
    except (TypeError, ValueError) as exc:
        raise Refused(f"{what} must be plain JSON data") from exc


@dataclass(frozen=True)
class Signal:
    """One witness variable at its native path; bit k of a value is index msb-k."""

    path: str
    width: int
    lsb: int = 0

    def __post_init__(self):
        if not isinstance(self.path, str) or PATH.fullmatch(self.path) is None:
            raise Refused(f"Signal path {self.path!r} is not a plain native path")
        if type(self.width) is not int or not 1 <= self.width <= 1024 or type(self.lsb) is not int \
                or self.lsb < 0:
            raise Refused(f"Signal {self.path} needs a positive width and a nonnegative lsb")


@dataclass(frozen=True)
class Witness:
    """A finite trace to exclude, built by an adapter from its own validated trace.

    `frames[j]` maps a declared signal path to an MSB-first string of 0/1/x/z of
    exactly its width, or None when unknown. Unknown bits are never pinned.
    """

    scope: str
    signals: tuple
    frames: tuple
    anchors: tuple          # one adapter text per frame, "" for none
    endpoint: str           # the target's violation, adapter-bound
    hypothesis: str = ""    # induction hypothesis (the SST property), adapter-bound
    prefix_frames: int = 0  # the induction prefix 0..prefix_frames-1 (1..n-1 when declared)
    source: dict = field(default_factory=dict)  # trace sha, run id, target, query, N, ...

    def __post_init__(self):
        if self.scope not in SCOPES:
            raise Refused(f"Unknown witness scope {self.scope!r}")
        declared = {}
        for signal in self.signals:
            if not isinstance(signal, Signal) or signal.path in declared:
                raise Refused("Witness signals must be distinct Signal records")
            declared[signal.path] = signal
        if not self.frames or len(self.anchors) != len(self.frames):
            raise Refused("A witness needs at least one frame and one anchor per frame")
        pinned = 0
        for index, frame in enumerate(self.frames):
            if not isinstance(frame, dict) or set(frame) - set(declared):
                raise Refused(f"Frame {index} names an undeclared signal")
            for path, value in frame.items():
                if value is None:
                    continue
                if not isinstance(value, str) or len(value) != declared[path].width \
                        or set(value.lower()) - set("01xz"):
                    raise Refused(f"Frame {index} value for {path} is not {declared[path].width} "
                                  "bits of 0/1/x/z")
                pinned += sum(bit in "01" for bit in value)
        for anchor in self.anchors:
            _text(anchor, "Anchor", allow_empty=True)
        _text(self.endpoint, "Endpoint")
        if self.endpoint.replace(" ", "") in TRIVIAL:
            raise Refused("The endpoint must be the target's violation, not a tautology")
        if self.scope == "initialized_cex" and (self.hypothesis or self.prefix_frames):
            raise Refused("An initialized counterexample has no induction prefix")
        if self.scope == "uninitialized_cti" and (self.hypothesis or self.prefix_frames):
            _text(self.hypothesis, "CTI hypothesis")
            if type(self.prefix_frames) is not int or not 1 <= self.prefix_frames < len(self.frames):
                raise Refused("A CTI prefix covers 1..n-1 frames, never the endpoint")
        if not isinstance(self.source, dict):
            raise Refused("Witness source must be a dict")
        _canonical(self.source, "Witness source")
        if not pinned:
            raise Refused("A witness with no resolved bit pins nothing")

    @property
    def declared(self):
        return {signal.path: signal for signal in self.signals}

    def key(self):
        """Digest of the witness, including its source binding."""
        return digest(_canonical({
            "scope": self.scope, "signals": [(s.path, s.width, s.lsb) for s in self.signals],
            "frames": [sorted(f.items()) for f in self.frames], "anchors": list(self.anchors),
            "endpoint": self.endpoint, "hypothesis": self.hypothesis,
            "prefix_frames": self.prefix_frames, "source": self.source}, "Witness").encode())


@dataclass(frozen=True)
class Candidate:
    """One upstream-admitted candidate, host-bound by the adapter (see trust boundary)."""

    name: str
    role: str
    text: str
    hold: Optional[tuple] = None   # (enable_path, value, output_paths) for hold_v1
    # (enable_path, value, ((output_path, host_bound_argument), ...)) for capture_v1
    capture: Optional[tuple] = None
    # (host_bound_antecedent, host_bound_consequent) for prev_v1: `(P) |=> (Q)`
    prev: Optional[tuple] = None
    # (host_bound_text, depth) for hist_v1
    hist: Optional[tuple] = None

    def __post_init__(self):
        if not isinstance(self.name, str) or QUERY.fullmatch(self.name) is None:
            raise Refused(f"Candidate name {self.name!r} is not a short identifier")
        if self.name in RESERVED:
            raise Refused(f"Candidate name {self.name} is reserved")
        if self.role not in ROLES:
            raise Refused(f"Unknown candidate role {self.role!r}")
        _text(self.text, f"Candidate {self.name}")
        if self.hold is not None:
            enable, value, outputs = self.hold
            if (self.role != "contract" or PATH.fullmatch(str(enable)) is None or value not in (0, 1)
                    or not outputs or any(PATH.fullmatch(str(p)) is None for p in outputs)):
                raise Refused(f"Candidate {self.name} has a malformed hold_v1 lowering")
        if self.capture is not None:
            enable, value, pairs = self.capture
            if (self.role != "contract" or self.hold is not None or PATH.fullmatch(str(enable)) is None
                    or value not in (0, 1) or not pairs
                    or any(PATH.fullmatch(str(p)) is None for p, _ in pairs)):
                raise Refused(f"Candidate {self.name} has a malformed capture_v1 lowering")
            for _, argument in pairs:
                _text(argument, f"Candidate {self.name} capture argument")
        if self.prev is not None:
            if (self.role != "contract" or self.hold is not None or self.capture is not None
                    or not isinstance(self.prev, tuple) or len(self.prev) != 2):
                raise Refused(f"Candidate {self.name} has a malformed prev_v1 lowering")
            for side in self.prev:
                _text(side, f"Candidate {self.name} prev_v1 side")
        if self.hist is not None:
            if (self.role != "contract" or self.hold is not None or self.capture is not None
                    or self.prev is not None or not isinstance(self.hist, tuple) or len(self.hist) != 2
                    or self.hist[1] not in (1, 2, 3)):
                raise Refused(f"Candidate {self.name} has a malformed hist_v1 lowering")
            _text(self.hist[0], f"Candidate {self.name} hist_v1 text")

    @classmethod
    def capture_v1(cls, name, text, ports, bind):
        """Lower an admitted capture_v1 text with the shared matcher; `bind` maps names to paths.

        Each $past argument keeps its exact text with only its port names host-bound.
        """
        try:
            found = capture_v1_shape(text, ports)
        except ValueError as exc:
            raise Refused(f"Candidate {name}: {exc}") from exc
        if found is None:
            raise Refused(f"Candidate {name} is not the {CAPTURE_SHAPE} template")
        enable, value, pairs = found
        try:
            host = (bind[enable], value,
                    tuple((bind[output], rebind_names(argument, bind)) for output, argument in pairs))
        except (KeyError, ValueError) as exc:
            raise Refused(f"Candidate {name} names {exc} without a host binding") from exc
        return cls(name, "contract", text, capture=host)

    @classmethod
    def prev_v1(cls, name, text, ports, bind):
        """Lower an admitted prev_v1 text with the shared matcher; `bind` maps names to paths.

        Each side keeps its exact text with only its port names host-bound.
        """
        try:
            found = prev_v1_shape(text, ports)
        except ValueError as exc:
            raise Refused(f"Candidate {name}: {exc}") from exc
        if found is None:
            raise Refused(f"Candidate {name} is not the {PREV_SHAPE} template")
        try:
            host = tuple(rebind_names(side, bind) for side in found)
        except (KeyError, ValueError) as exc:
            raise Refused(f"Candidate {name} names {exc} without a host binding") from exc
        return cls(name, "contract", text, prev=host)

    @classmethod
    def hist_v1(cls, name, text, ports, bind):
        """Lower an admitted hist_v1 text with the shared matcher; `bind` maps names to paths."""
        try:
            found = hist_v1_shape(text, ports)
        except ValueError as exc:
            raise Refused(f"Candidate {name}: {exc}") from exc
        if found is None:
            raise Refused(f"Candidate {name} is not the {HIST_SHAPE} template")
        try:
            host = hist_rebind(text, bind)
        except ValueError as exc:
            raise Refused(f"Candidate {name} names {exc} without a host binding") from exc
        return cls(name, "contract", text, hist=(host, found[2]))

    @classmethod
    def hold_v1(cls, name, text, ports, bind):
        """Lower an admitted hold_v1 text with the shared matcher; `bind` maps names to paths."""
        found = hold_v1_shape(text, ports)
        if found is None:
            raise Refused(f"Candidate {name} is not the {HOLD_SHAPE} template")
        enable, value, outputs = found
        try:
            host = (bind[enable], value, tuple(bind[p] for p in outputs))
        except KeyError as exc:
            raise Refused(f"Candidate {name} names {exc} without a host binding") from exc
        return cls(name, "contract", text, host)

    def terms(self, index, witness):
        """The candidate's constraint at frame `index` of `witness`."""
        if self.hold is not None:
            if index == 0:
                return []   # no $past before the window
            enable, value, outputs = self.hold
            held = " && ".join(f"{p} == $past({p})" for p in outputs)
            return [f"(($past({enable}) != 1'b{value}) || ({held}))"]
        if self.capture is not None:
            if index == 0:
                return []   # no $past before the window
            enable, value, pairs = self.capture
            captured = " && ".join(f"{p} == $past({argument})" for p, argument in pairs)
            return [f"(($past({enable}) != 1'b{value}) || ({captured}))"]
        if self.prev is not None:
            if index == 0:
                return []   # no $past before the window: nothing is required at its first frame
            antecedent, consequent = self.prev
            return [f"((!$past({antecedent})) || ({consequent}))"]
        if self.hist is not None:
            return [f"({self.hist[0]})"]   # every frame; see the module docstring for j < depth
        if self.role == "helper":
            # An induction lemma constrains the declared prefix only, like the hypothesis.
            return [f"({self.text})"] if index < witness.prefix_frames else []
        return [f"({self.text})"]

    def identity(self):
        identity = {"role": self.role, "text": self.text,
                    "hold": None if self.hold is None else [self.hold[0], self.hold[1], list(self.hold[2])]}
        if self.capture is not None:   # absent otherwise, so every earlier check_key is unchanged
            identity["capture"] = [self.capture[0], self.capture[1], [list(p) for p in self.capture[2]]]
        if self.prev is not None:      # likewise absent otherwise
            identity["prev"] = list(self.prev)
        if self.hist is not None:      # likewise absent otherwise
            identity["hist"] = list(self.hist)
        return identity

    @property
    def shape(self):
        return (HOLD_SHAPE if self.hold else CAPTURE_SHAPE if self.capture else PREV_SHAPE if self.prev
                else HIST_SHAPE if self.hist else None)


def pins(witness, index):
    """Equalities for the resolved bits of frame `index`; x/z/unknown bits are omitted."""
    terms, declared = [], witness.declared
    for path, value in sorted(witness.frames[index].items()):
        if value is None:
            continue
        signal = declared[path]
        if set(value) <= set("01"):
            terms.append(f"{path} == {signal.width}'b{value}" if signal.width > 1
                         else f"{path} == 1'b{value}")
            continue
        msb = signal.lsb + signal.width - 1
        for offset, bit in enumerate(value):
            if bit in "01":
                select = f"{path}[{msb - offset}]" if signal.width > 1 else path
                terms.append(f"{select} == 1'b{bit}")
    return terms


def sequence(witness, candidates=()):
    """`F0 ##1 ... ##1 F(n-1)` with each candidate's in-window constraint."""
    if any(c.role == "helper" for c in candidates) and witness.prefix_frames < 1:
        raise Refused("A helper is only gated on a witness that declares its induction prefix")
    last = len(witness.frames) - 1
    frames = []
    for index in range(last + 1):
        terms = [witness.anchors[index]] if witness.anchors[index] else []
        terms += pins(witness, index)
        if index < witness.prefix_frames:
            terms.append(f"({witness.hypothesis})")
        for candidate in candidates:
            terms += candidate.terms(index, witness)
        if index == last:
            terms.append(f"({witness.endpoint})")
        frames.append("(" + " && ".join(terms or ["1'b1"]) + ")")
    return " ##1 ".join(frames)


def queries(prefix, candidates, joint=True):
    """Query plan: baseline (no candidate), one per candidate, and a joint query for >1."""
    if QUERY.fullmatch(prefix) is None:
        raise Refused(f"Query prefix {prefix!r} is not a short identifier")
    names = [c.name for c in candidates]
    if len(set(names)) != len(names):
        raise Refused("Candidate names must be distinct")
    plan = {f"{COVER_PREFIX}{prefix}_BASE": ()}
    plan.update({f"{COVER_PREFIX}{prefix}_{c.name}": (c,) for c in candidates})
    if joint and len(candidates) > 1:
        plan[f"{COVER_PREFIX}{prefix}_JOINT"] = tuple(candidates)
    return plan


def baseline_of(plan):
    """The one query with no candidate; refused if absent or ambiguous."""
    bases = [name for name, cands in plan.items() if not cands]
    if len(bases) != 1:
        raise Refused(f"A plan needs exactly one baseline query, found {len(bases)}")
    return bases[0]


def cover_lines(witness, plan, *, kind="blocking_gate", seconds=60):
    """Tcl lines for one context: declare every cover, then prove each one alone."""
    if QUERY.fullmatch(kind) is None or type(seconds) is not int or not 1 <= seconds <= 3600:
        raise Refused("Query kind or time limit is malformed")
    baseline_of(plan)
    lines = [f"cover -name {name} {{{sequence(witness, cands)}}}" for name, cands in plan.items()]
    lines += [f"civ::prove {name} {kind} -time_limit {seconds}s" for name in plan]
    return lines


def cover_status(event):
    """The accepted ordinary cover convention, else "unknown"."""
    if not isinstance(event, dict) or any(event.get(k) != "0" for k in ("helper", "sst", "target_bound")):
        return "unknown"
    status = event.get("status")
    if status == event.get("validity_status") == event.get("raw_reason") and status in ("covered",
                                                                                        "unreachable"):
        return status
    return "unknown"


def classify(events, plan, *, kind="blocking_gate"):
    """{query: {status, verdict}}. A blocked/not_blocked claim needs a covered baseline.

    Only one record of exactly this cover in the native task and query kind counts.
    """
    def record(name):
        rows = [e for e in events if e.get("event") == "property" and e.get("query_kind") == kind
                and e.get("property") in (name, f"{NATIVE_TASK}::{name}")]
        others = [e for e in events if e.get("event") == "property"
                  and str(e.get("property", "")).endswith("::" + name)
                  and e.get("property") != f"{NATIVE_TASK}::{name}"]
        return rows[0] if len(rows) == 1 and not others else None
    base = baseline_of(plan)
    baseline = cover_status(record(base))
    out = {base: {"status": baseline, "verdict": "baseline_" + baseline, "candidates": []}}
    for name, cands in plan.items():
        if name == base:
            continue
        status = cover_status(record(name))
        if baseline != "covered":
            verdict = "inconclusive_context"
        else:
            verdict = {"unreachable": "blocked", "covered": "not_blocked"}.get(status, "inconclusive")
        out[name] = {"status": status, "verdict": verdict, "candidates": [c.name for c in cands]}
    return out


def gate_record(witness, plan, results, *, context_sha256, context_pins=None, kind="blocking_gate"):
    """Bindings for one batched check.

    `check_key` decides exact post-proof reuse: it binds the kind, scope, window,
    induction prefix, witness (with its source), the adapter's context digest and
    source pins, each candidate's role, text and host-bound hold paths, and the
    rendered sequence. Candidate and query names are not part of the identity.
    """
    pins_ = dict(context_pins or {})
    _canonical(pins_, "Context pins")
    rows = {}
    for name, cands in plan.items():
        text = sequence(witness, cands)
        sequence_sha = digest(text.encode())
        identity = [c.identity() for c in cands]
        rows[name] = {"candidates": [dict(c.identity(), name=c.name, shape=c.shape) for c in cands],
                      "sequence_sha256": sequence_sha, **results.get(name, {})}
        rows[name]["check_key"] = digest(_canonical({
            "kind": kind, "scope": witness.scope, "window": len(witness.frames),
            "prefix_frames": witness.prefix_frames, "witness": witness.key(),
            "context_sha256": context_sha256, "context_pins": pins_,
            "candidates": sorted(identity, key=lambda c: json.dumps(c, sort_keys=True)),
            "sequence_sha256": sequence_sha}, "Check key").encode())
    return {"kind": kind, "scope": witness.scope, "window": len(witness.frames),
            "prefix_frames": witness.prefix_frames, "witness_sha256": witness.key(),
            "context_sha256": context_sha256, "context_pins": pins_, "baseline": baseline_of(plan),
            "source": dict(witness.source), "queries": rows,
            "note": "blocked means the candidate excludes this finite witness in this context; "
                    "it is eligibility for an independent proof, never validity or a P verdict"}
