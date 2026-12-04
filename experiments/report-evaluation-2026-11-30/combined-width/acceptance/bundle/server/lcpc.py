#!/usr/bin/env python3
"""Portable BH long direct proof: the unchanged fresh-companion lcgc.py (pinned-target reader; the portable controller
never writes a target switch) with this lane's area and clean-source pin taken from the portable.json staged beside
it. The long proof itself is unchanged: 2 engine jobs. --ws must be the configured workspace."""
import sys
from pathlib import Path

sys.dont_write_bytecode = True
_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(_DIR))
import portcfg  # noqa: E402
import lcgc  # noqa: E402  (unchanged staged copy; sets its historical area, overridden next)

CONFIG = portcfg.load(_DIR / "portable.json", portcfg.SERVER_KEYS)
lcgc.AREA = lcgc.longc.AREA = lcgc.longc.longh.AREA = CONFIG["server_area"]    # this process only
lcgc.fr.COMMIT, lcgc.fr.WORKTREE = CONFIG["commit"], CONFIG["worktree"]        # fixed_retry's clean-source check
longc = lcgc.longc
if __name__ == "__main__":
    portcfg.guard_ws(CONFIG, sys.argv)
    raise SystemExit(longc.main())
