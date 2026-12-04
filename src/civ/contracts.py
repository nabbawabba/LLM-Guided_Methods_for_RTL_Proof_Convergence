"""Replay concrete initialized VCD witnesses of the shared-input contract toy."""

import argparse
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterator, List, Sequence, Tuple


@dataclass(frozen=True)
class Sample:
    tag: int
    left: int
    right: int
    history: int

    def fails(self, target: str) -> bool:
        if target == "P_EQ":
            return bool(self.tag and self.history and self.left != self.right)
        if target == "P_NO_BOTH":
            return bool(self.tag and not self.history and self.left and self.right)
        raise ValueError(f"Unsupported fixture target {target!r}")


SIGNALS = ("clk", "rst", "tag", "left", "right", "history")
TARGETS = {"P_EQ": "bad_eq", "P_NO_BOTH": "bad_no_both"}


def _vcd_events(path: Path) -> Tuple[Dict[str, str], Iterator[Dict[str, str]]]:
    """Accept Jasper's scalar VCD lane for the named local_cut top."""
    declarations: Dict[str, str] = {}
    scope: List[str] = []
    lines = iter(path.read_text(encoding="utf-8").splitlines())
    for line in lines:
        words = line.strip().split()
        if not words:
            continue
        if words[0] == "$scope":
            scope.append(words[2])
        elif words[0] == "$upscope":
            scope.pop()
        elif words[0] == "$var" and scope == ["local_cut"]:
            name = words[4]
            if name in SIGNALS:
                if words[2] != "1" or name in declarations:
                    raise ValueError(f"Expected one scalar declaration for local_cut.{name}")
                declarations[name] = words[3]
        elif words[0] == "$enddefinitions":
            break
    missing = set(SIGNALS) - declarations.keys()
    if missing:
        raise ValueError("Missing local-cut VCD signals: " + ", ".join(sorted(missing)))

    def events() -> Iterator[Dict[str, str]]:
        values: Dict[str, str] = {}
        for line in lines:
            value = line.strip()
            if value.startswith("#"):
                yield values.copy()
            elif value and value[0] in "01xXzZ":
                values[value[1:]] = value[0]
            elif value.startswith(("b", "B")):
                bits, identifier = value[1:].split()
                values[identifier] = bits
        yield values

    return declarations, events()


def read_witness(path: Path, target: str, trace_length: int) -> Tuple[Sample, ...]:
    """Read resolved rising-edge samples and verify the selected first failure."""
    declarations, events = _vcd_events(path)
    samples = []
    previous_clock = "0"
    for values in events:
        clock = values.get(declarations["clk"], "0")
        if clock == "1" and previous_clock == "0":
            sample = [values.get(declarations[name]) for name in SIGNALS[1:]]
            if any(value not in {"0", "1"} for value in sample) or sample[0] != "0":
                raise ValueError("Expected concrete, post-reset rising-edge samples")
            samples.append(Sample(*map(int, sample[1:])))
        if clock not in {"0", "1"}:
            raise ValueError("Expected a resolved replay clock")
        previous_clock = clock
    if len(samples) != trace_length or trace_length < 1:
        raise ValueError(f"Expected {trace_length} samples, found {len(samples)}")
    if not samples[-1].fails(target) or any(sample.fails(target) for sample in samples[:-1]):
        raise ValueError("Expected the selected assertion to first fail on the last sample")
    return tuple(samples)


def replay_sequence(target: str, samples: Sequence[Sample]) -> str:
    """Pin the exact prefix and endpoint in the initialized connected model."""
    if not samples or not samples[-1].fails(target) or any(
        sample.fails(target) for sample in samples[:-1]
    ):
        raise ValueError("Expected a concrete prefix with the target first failing at its endpoint")
    failure = "check_targets." + TARGETS[target]
    frames = []
    for index, sample in enumerate(samples):
        terms = [
            "!rst",
            "first_sample" if index == 0 else "!first_sample",
            f"tag == 1'b{sample.tag}",
            f"left == 1'b{sample.left}",
            f"right == 1'b{sample.right}",
            f"history == 1'b{sample.history}",
            failure if index == len(samples) - 1 else "!" + failure,
        ]
        frames.append("(" + " && ".join(terms) + ")")
    return " ##1 ".join(frames)


def projection_sequence(side: str, samples: Sequence[Sample]) -> str:
    """Build a diagnostic query that forgets the peer and all other observations."""
    if side not in {"left", "right"} or not samples:
        raise ValueError("Expected a left/right diagnostic projection and a concrete prefix")
    frames = []
    for index, sample in enumerate(samples):
        first = "first_sample" if index == 0 else "!first_sample"
        frames.append(f"(!rst && {first} && {side} == 1'b{getattr(sample, side)})")
    return " ##1 ".join(frames)


def replay_outcome(status: str) -> str:
    """Classify a completed initialized cover without turning unknown into UNSAT."""
    return {"covered": "sat", "unreachable": "unsat"}.get(status, "unknown")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", choices=TARGETS)
    parser.add_argument("vcd", type=Path)
    parser.add_argument("trace_length", type=int)
    parser.add_argument("--projection", choices=("left", "right"))
    args = parser.parse_args()
    samples = read_witness(args.vcd, args.target, args.trace_length)
    if args.projection:
        print(projection_sequence(args.projection, samples))
    else:
        print(replay_sequence(args.target, samples))


if __name__ == "__main__":
    main()
