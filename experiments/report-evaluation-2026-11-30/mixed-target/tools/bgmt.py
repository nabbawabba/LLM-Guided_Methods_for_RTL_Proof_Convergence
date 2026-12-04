#!/usr/bin/env python3
"""mixed-target branch final: the unchanged fresh-companion bgfc.py (b2_final with the switch-aware root/child witness
check), imported only after lcmt has set this lane's area and deployed pin, so pair_final / b2_final bind them."""
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import lcmt  # noqa: E402,F401  (area and pin first)
import bgfc  # noqa: E402  (installs CFinal into b2_final)

if __name__ == "__main__":
    raise SystemExit(bgfc.b2_final.main())
