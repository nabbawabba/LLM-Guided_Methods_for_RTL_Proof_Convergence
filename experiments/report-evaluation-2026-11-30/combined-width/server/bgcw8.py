#!/usr/bin/env python3
"""combined-width branch final (shared / bh / m2) at 8 engine jobs, for run AND audit.

The portable bundle's unchanged lcpc (area and pin from the staged portable.json, which must declare h_proof_jobs 8)
and bgfc (b2_final), with the fresh-width generated fixed_retry.py set to FINAL_JOBS = 8 and the runner's width
readback on, in this process only, exactly as fresh-width bgfw.py does. Every other stage keeps the defaults (2).
--ws must be the configured workspace."""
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
    lcpc.portcfg.guard_ws(lcpc.CONFIG, sys.argv if argv is None else ["x"] + list(argv))
    return bgfc.b2_final.main(argv)


if __name__ == "__main__":
    raise SystemExit(main())
