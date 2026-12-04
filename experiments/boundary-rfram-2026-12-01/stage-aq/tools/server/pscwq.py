#!/usr/bin/env python3
"""Stage AQ premise / sibling entry: aqcap.apply (every run of the cell carries the anomaly listing;
serv_global.MAX_HELPERS 2 -> 4 in this process), then the Stage U entry pscwu.py (unchanged bytes, staged beside this
file) as __main__ with the same argv. prem.py places premises and conditional helpers with serv_global.MAX_HELPERS."""
import runpy
import sys
from pathlib import Path

sys.dont_write_bytecode = True
_DIR = Path(__file__).resolve().parent
if str(_DIR) not in sys.path:
    sys.path.insert(0, str(_DIR))
import aqcap  # noqa: E402

if __name__ == "__main__":
    aqcap.apply(sys.argv[1:])
    path = _DIR / "pscwu.py"
    sys.argv[0] = str(path)
    runpy.run_path(str(path), run_name="__main__")
