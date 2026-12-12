#!/usr/bin/env python3
"""All-8 stage 1: the branch final (Stage P bgcl8.py, unchanged bytes, through Stage U ucase: 8 jobs + readback,
detstamp) with longh.check bound to fixed_retry.FINAL_JOBS, so a long-continuation certificate proved at 8 re-derives
in the final. Nothing else changes; bgcl8.py's own width checks and settings run as before.
Fix 2026-12-07 (v entry): a8o.bind binds fixed_retry.Diagnostic.original_stage (root P0 / retry re-read) to the
root's declared consumer width; otherwise identical to the u entry."""
import sys
from pathlib import Path

sys.dont_write_bytecode = True
_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(_DIR))
import ucase  # noqa: E402
import a8w  # noqa: E402
import a8o  # noqa: E402

if __name__ == "__main__":
    import runpy
    ucase.apply()
    import lcpc
    a8w.patch_longh(lcpc.longc.longh)
    a8o.bind(lcpc.longc.fr)
    path = _DIR / "bgcl8.py"
    sys.argv[0] = str(path)
    runpy.run_path(str(path), run_name="__main__")
