#!/usr/bin/env python3
"""Stage L branch final (shared / bh / m2) at 8 engine jobs, prove limit = floor(remaining - 25) (cap 1800), run AND audit.

Stage I bgci8.py plus ONE addition: in `run` mode detstamp.start() records per-target determination stamps (read-only
sidecar on the run's jg.log, written to <area>/stamps/). The proof, widths and every check are unchanged.

combined-width bgcw8.py (sha256 of the accepted copy in its README) with ONE addition: after the final chain is
imported, sicap.apply() sets extend_solve.MAX_SECONDS and final_solve.MAX_SECONDS from 300 to 600 in this process.
Width (FINAL_JOBS 8 + runner readback) and every check are bgcw8's. --ws must be the configured workspace."""
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
FINAL_WIDTH, SCREEN_WIDTH = 8, 8


def main(argv=None):
    import lcpc                                   # area and pin first (pair_final / b2_final copy them at import)
    import fixed_retry as fr
    if fr is not lcpc.longc.fr or getattr(fr, "FINAL_JOBS", None) != 2 or getattr(fr, "WIDTH_READBACK", None) is not False:
        raise SystemExit("fixed_retry.py is not the generated fresh-width copy at its defaults")
    if lcpc.CONFIG["h_proof_jobs"] != SCREEN_WIDTH:
        raise SystemExit(f"portable.json declares h_proof_jobs {lcpc.CONFIG['h_proof_jobs']}, not {SCREEN_WIDTH}")
    fr.FINAL_JOBS, fr.WIDTH_READBACK = FINAL_WIDTH, True
    import bgfc                                   # installs the switch-aware final into b2_final
    if bgfc.b2_final.fr is not fr:
        raise SystemExit("b2_final does not use the generated fixed_retry")
    import sicap                                  # Stage I: final cap 600 (extend_solve + final_solve)
    sicap.apply()
    lcpc.portcfg.guard_ws(lcpc.CONFIG, sys.argv if argv is None else ["x"] + list(argv))
    return bgfc.b2_final.main(argv)


if __name__ == "__main__":
    import detstamp                               # Stage L: per-target determination stamps (run mode only)
    finish = detstamp.start(sys.argv[1:], "final")
    try:
        raise SystemExit(main())
    finally:
        finish()
