#!/usr/bin/env python3
"""Portable branch final (shared / bh / m2): the unchanged fresh-companion bgfc.py (b2_final) after lcpc has set the
configured area and pin. pair_final and b2_final copy that area into final_solve at import, so lcpc comes first.
The final connected solve is unchanged: 2 engine jobs. --ws must be the configured workspace."""
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import lcpc  # noqa: E402  (area and pin first)
import bgfc  # noqa: E402

if __name__ == "__main__":
    lcpc.portcfg.guard_ws(lcpc.CONFIG, sys.argv)
    raise SystemExit(bgfc.b2_final.main())
