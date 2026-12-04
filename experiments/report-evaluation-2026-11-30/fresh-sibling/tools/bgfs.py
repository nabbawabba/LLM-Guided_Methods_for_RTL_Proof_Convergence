#!/usr/bin/env python3
"""fresh-sibling stock branch final (fallback on S, or the stock route): mixed-target bgmt.py with this lane's area."""
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import lcfs  # noqa: E402,F401  (area and pin first)
import bgfc  # noqa: E402  (installs CFinal into b2_final)

if __name__ == "__main__":
    raise SystemExit(bgfc.b2_final.main())
