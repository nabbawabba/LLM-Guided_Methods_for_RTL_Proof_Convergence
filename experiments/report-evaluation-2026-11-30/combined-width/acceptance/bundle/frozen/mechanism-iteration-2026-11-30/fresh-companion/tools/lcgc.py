#!/usr/bin/env python3
"""fresh-companion BH long direct proof: the staged unchanged m2 longc.py with this lane's area, the clean unified pin
(worktrees/fresh-companion-57128e7 at 57128e7) as the source fixed_retry checks, and a pin reader that honours one
recorded remaining-target switch (<cell>/target-switch.json, written once by the controller, noclobber).

Pin rule: without a switch, --driving must equal role-target.json (unchanged). With a switch {from, to, at},
role-target.json must name `from` and --driving must be `to`; nothing else is accepted.
"""
import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import longc  # noqa: E402

AREA = "artifacts/mechanism-iteration-20261130/fresh-companion"
SWITCH_FILE = "target-switch.json"
longc.AREA = longc.longh.AREA = AREA        # this process only: LongRun / LongProof accept this lane's cells
longc.fr.COMMIT, longc.fr.WORKTREE = "57128e7", "worktrees/fresh-companion-57128e7"
fr = longc.fr
_read_pin = longc.longh.read_pin


def switch_of(server_cell):
    path = Path(server_cell) / SWITCH_FILE
    if not path.is_file():
        return None
    s = json.loads(path.read_bytes())
    if set(s) != {"at", "from", "to", "t"} or s["at"] not in ("p0", "retry") or {s["from"], s["to"]} != {"rd", "pc"}:
        raise fr.Refused("switch", f"malformed {SWITCH_FILE}: {s}")
    return s


def read_pin(server_cell, driving):
    s = switch_of(server_cell)
    if s is None:
        return _read_pin(server_cell, driving)
    pin = _read_pin(server_cell, s["from"])            # the lead pin is unchanged
    if driving != s["to"]:
        raise fr.Refused("pin", f"--driving {driving} is not the recorded switch target {s['to']}")
    return dict(pin, switch=s)


def drivings(server_cell, driving):
    """(root driving, child driving) for a final or long proof given the current --driving."""
    s = switch_of(server_cell)
    if s is None:
        return driving, driving
    if driving != s["to"]:
        raise fr.Refused("switch", f"--driving {driving} is not the recorded switch target {s['to']}")
    return (s["to"] if s["at"] == "p0" else s["from"]), s["to"]


longc.longh.read_pin = read_pin
if __name__ == "__main__":
    raise SystemExit(longc.main())
