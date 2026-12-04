#!/usr/bin/env python3
"""fresh-sibling BH long direct proof (stock route, used when no premise is admissible): mixed-target lcmt.py with
this lane's server area; the deployed pin (57128e7 + least-served child, d5e95b2) comes from the staged deploy.json."""
import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True
_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(_DIR))
import lcgc  # noqa: E402  (unchanged staged copy: switch-aware pin reader)

DEPLOY = json.loads((_DIR / "deploy.json").read_bytes())
AREA = "artifacts/report-evaluation-20261130/fresh-sibling"
lcgc.AREA = lcgc.longc.AREA = lcgc.longc.longh.AREA = AREA      # this process only: this lane's cells
lcgc.fr.COMMIT, lcgc.fr.WORKTREE = DEPLOY["commit"], DEPLOY["worktree"]
longc = lcgc.longc
drivings, read_pin, switch_of = lcgc.drivings, lcgc.read_pin, lcgc.switch_of
if __name__ == "__main__":
    raise SystemExit(longc.main())
