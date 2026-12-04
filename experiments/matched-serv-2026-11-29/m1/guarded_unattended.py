#!/usr/bin/env python3
"""Wall-cutoff guard around the frozen `civ.unattended` coordinator (external; edits no source).

    python3 -B guarded_unattended.py --budget-seconds B --guard-file F -- run <unattended run args>

Imports `civ.unattended` from PYTHONPATH (the pinned peer), wraps three existing `Segment` hooks with a
timed entry, then calls the unchanged `civ.unattended.main`. The loop, prompts, requests, admission and
verification are untouched; only *whether* a hook may start, and how long a model wait may last, change.

  Segment.step    t0 = monotonic entry of the FIRST step (the first native solve). At or after
                  t0 + B no controller step is dispatched: `Stop("wall_cutoff")` before the inflight
                  marker, so nothing is uncertain. A step dispatched before the cutoff runs to its end
                  (it is never interrupted; shared processes are never signalled).
  Segment.turn    at or after the cutoff no request is read and no turn is reserved or paid.
  Segment.launch  the model wait is capped: the provider's --timeout (and so the coordinator's own
                  timeout + grace) uses min(model_timeout, remaining) for this one call; the bound
                  configuration in case.json is unchanged. A capped turn that times out becomes
                  `Stop("wall_cutoff", during="model_turn")`, an ordinary censor.

The coordinator's own `Stop` handling then writes its summary (outcome `stopped:wall_cutoff`) and its
read-only final status, exactly as for any other stop. Every decision is appended to --guard-file
(JSON lines, monotonic seconds), separately from the native evidence.
"""

import json
import os
import sys
import time

CUTOFF = "wall_cutoff"
CAP_TOLERANCE_SECONDS = 1.0


class Guard:
    def __init__(self, budget, path, clock=time.monotonic):
        if not (isinstance(budget, (int, float)) and 0 < budget <= 86400):
            raise ValueError("budget must be in (0, 86400] seconds")
        self.budget, self.path, self.clock = float(budget), path, clock
        self.t0 = self.deadline = None
        self.steps = 0

    def record(self, event, **fields):
        row = dict(event=event, monotonic=self.clock(), t0=self.t0, deadline=self.deadline, **fields)
        with open(self.path, "a") as handle:
            handle.write(json.dumps(row, sort_keys=True, default=str) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        return row

    def remaining(self):
        return None if self.deadline is None else self.deadline - self.clock()


def install(module, guard):
    """Wrap module.Segment.step/turn/launch in place; returns the originals (for tests)."""
    Segment, Stop = module.Segment, module.Stop
    original = {name: getattr(Segment, name) for name in ("step", "turn", "launch")}

    def step(self, turn=None):
        if guard.t0 is None:
            guard.t0 = guard.clock()
            guard.deadline = guard.t0 + guard.budget
            guard.record("t0", definition="monotonic entry of the first controller step (first native solve)",
                         budget_seconds=guard.budget)
        left = guard.remaining()
        if left <= 0:
            guard.record("cutoff", hook="step", remaining=left, with_response=turn is not None)
            raise Stop(CUTOFF, hook="step", remaining_seconds=left, with_response=turn is not None,
                       note="no controller step is dispatched after the wall cutoff; an ordinary censor")
        guard.steps += 1
        start = guard.clock()
        guard.record("step_start", seq=guard.steps, remaining=left, with_response=turn is not None)
        try:
            out = original["step"](self, turn)
        except BaseException as exc:
            guard.record("step_end", seq=guard.steps, start=start, error=f"{type(exc).__name__}: {exc}")
            raise
        rounds = (out or {}).get("rounds") or []
        guard.record("step_end", seq=guard.steps, start=start, status=(out or {}).get("status"),
                     outcome=(out or {}).get("outcome"),
                     consumers=[(r or {}).get("consumer") for r in rounds if (r or {}).get("consumer")],
                     crossed_deadline=guard.clock() > guard.deadline)
        return out

    def turn(self, status):
        left = guard.remaining()
        if left is not None and left <= 0:
            guard.record("cutoff", hook="turn", remaining=left, round=status.get("round"), kind=status.get("kind"))
            raise Stop(CUTOFF, hook="turn", remaining_seconds=left, round=status.get("round"),
                       note="no request is read and no model turn is reserved after the wall cutoff")
        return original["turn"](self, status)

    def launch(self, directory, raw, r, sha, driver, mode, kind="contract"):
        left = guard.remaining()
        if left is not None and left <= 0:
            # Defensive: turn() already checks. Raised before the reservation directory exists.
            guard.record("cutoff", hook="launch", remaining=left, turn=directory.name)
            raise Stop(CUTOFF, hook="launch", remaining_seconds=left, turn=directory.name)
        configured = float(self.bound["model_timeout"])
        capped = left is not None and left < configured
        timeout = left if capped else configured
        start = guard.clock()
        guard.record("turn_start", turn=directory.name, kind=kind, remaining=left,
                     configured_timeout=configured, timeout=timeout, capped=capped)
        bound = self.bound
        self.bound = dict(bound, model_timeout=timeout)     # this call only; case.json is unchanged
        try:
            original["launch"](self, directory, raw, r, sha, driver, mode, kind)
        except Stop as exc:
            timed_out = bool(exc.details.get("timed_out"))
            # A capped turn that failed at the deadline hit the cap; an earlier failure stays a real failure.
            at_cap = capped and guard.clock() >= guard.deadline - CAP_TOLERANCE_SECONDS
            guard.record("turn_end", turn=directory.name, start=start, stop=exc.reason, timed_out=timed_out,
                         capped=capped, at_cap=at_cap)
            if at_cap and exc.reason == "model_turn_failed":
                guard.record("cutoff", hook="model_turn", turn=directory.name, original_stop=exc.reason)
                raise Stop(CUTOFF, hook="model_turn", turn=directory.name, capped_timeout_seconds=timeout,
                           original=exc.details,
                           note="the model wait was capped by the remaining budget; an ordinary censor") from exc
            raise
        except BaseException as exc:
            guard.record("turn_end", turn=directory.name, start=start, error=f"{type(exc).__name__}: {exc}")
            raise
        finally:
            self.bound = bound
        guard.record("turn_end", turn=directory.name, start=start, capped=capped)

    Segment.step, Segment.turn, Segment.launch = step, turn, launch
    return original


def main(argv=None):
    argv = sys.argv[1:] if argv is None else list(argv)
    if "--" not in argv:
        print("usage: guarded_unattended.py --budget-seconds B --guard-file F -- run ...", file=sys.stderr)
        return 1
    split = argv.index("--")
    own, rest = argv[:split], argv[split + 1:]
    options = dict(zip(own[::2], own[1::2]))
    if sorted(options) != ["--budget-seconds", "--guard-file"] or len(own) != 4 or rest[:1] != ["run"]:
        print("usage: guarded_unattended.py --budget-seconds B --guard-file F -- run ...", file=sys.stderr)
        return 1
    from civ import unattended   # the pinned peer, from PYTHONPATH
    guard = Guard(float(options["--budget-seconds"]), options["--guard-file"])
    guard.record("installed", unattended=unattended.__file__, budget_seconds=guard.budget)
    install(unattended, guard)
    return unattended.main(rest)


if __name__ == "__main__":
    raise SystemExit(main())
