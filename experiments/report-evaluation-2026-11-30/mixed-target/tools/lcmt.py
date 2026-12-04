#!/usr/bin/env python3
"""mixed-target BH long direct proof: the unchanged fresh-companion lcgc.py (switch-aware pin reader) with this lane's
server area and the deployed source pin of deploy.json (57128e7 + apply_mixed_target.py), staged beside it."""
import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True
_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(_DIR))
import lcgc  # noqa: E402  (unchanged staged copy)

DEPLOY = json.loads((_DIR / "deploy.json").read_bytes())
AREA = "artifacts/report-evaluation-20261130/mixed-target"
lcgc.AREA = lcgc.longc.AREA = lcgc.longc.longh.AREA = AREA      # this process only: this lane's cells
lcgc.fr.COMMIT, lcgc.fr.WORKTREE = DEPLOY["commit"], DEPLOY["worktree"]   # fixed_retry's clean-source check
longc = lcgc.longc
drivings, read_pin, switch_of = lcgc.drivings, lcgc.read_pin, lcgc.switch_of
if __name__ == "__main__":
    raise SystemExit(longc.main())
