#!/usr/bin/env python3
"""All-8 stage 1: the BH long direct continuation (Stage P lccw.py through Stage U ucase) at 8 engine jobs + readback.
Exactly lccw.py's steps (lcpc chain, fixed_retry defaults checked, longc.main) with the three new cases added
(ucase.apply) and a8w: fixed_retry FINAL_JOBS 8 + WIDTH_READBACK, longh.check bound to that width.
Fix 2026-12-07 (v entry): a8o.bind binds fixed_retry.Diagnostic.original_stage (root P0 / retry re-read) to the
root's declared consumer width; otherwise identical to the u entry."""
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import ucase  # noqa: E402
import a8w  # noqa: E402
import a8o  # noqa: E402


def main():
    ucase.apply()
    import lcpc
    fr = lcpc.longc.fr
    if getattr(fr, "FINAL_JOBS", None) != 2 or getattr(fr, "WIDTH_READBACK", None) is not False:
        raise SystemExit("fixed_retry.py is not the generated fresh-width copy at its defaults")
    if lcpc.CONFIG["h_proof_jobs"] != a8w.WIDTH:
        raise SystemExit(f"portable.json declares h_proof_jobs {lcpc.CONFIG['h_proof_jobs']}, not {a8w.WIDTH}")
    a8w.widths(fr)
    a8w.patch_longh(lcpc.longc.longh)
    a8o.bind(fr)
    lcpc.portcfg.guard_ws(lcpc.CONFIG, sys.argv)
    return lcpc.longc.main()


if __name__ == "__main__":
    raise SystemExit(main())
