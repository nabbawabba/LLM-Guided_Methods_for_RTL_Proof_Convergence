#!/usr/bin/env python3
"""combined-width BH long direct continuation: the portable bundle's unchanged lcpc (longc), with the fresh-width
generated fixed_retry.py checked to carry its defaults in this process (2 engine jobs, no readback), exactly as
fresh-width lcgw.py does. The continuation keeps width 2 and its own allowance. --ws must be the configured workspace."""
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import lcpc  # noqa: E402  (unchanged staged copy: area and pin from portable.json)

fr = lcpc.longc.fr
if getattr(fr, "FINAL_JOBS", None) != 2 or getattr(fr, "WIDTH_READBACK", None) is not False:
    raise SystemExit("fixed_retry.py is not the generated fresh-width copy at its defaults")
longc = lcpc.longc
if __name__ == "__main__":
    lcpc.portcfg.guard_ws(lcpc.CONFIG, sys.argv)
    raise SystemExit(longc.main())
