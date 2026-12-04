#!/usr/bin/env python3
"""Stage U: bgcl8.py (Stage P bytes, unchanged) with the three new cases in final_solve.CASES / fixed_retry.CASES
(ucase.py), same process, same argv."""
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import ucase  # noqa: E402

if __name__ == "__main__":
    ucase.run_entry("bgcl8.py")
