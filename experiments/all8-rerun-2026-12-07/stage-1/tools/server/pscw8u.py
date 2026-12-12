#!/usr/bin/env python3
"""All-8 stage 1: the fresh-sibling premise entry (Stage P pscw.py, unchanged bytes, through Stage U ucase) with every
verb at 8 engine jobs + readback. pscw.bind runs unchanged (its default checks, the final verbs' 8 + readback, sicap),
then, for every verb, a8w sets fixed_retry FINAL_JOBS 8 + WIDTH_READBACK and binds longh.check and prem.SibLong.check
to that width. The M2 cut query is a native consumer phase of the job and runs at the job's engine_jobs (8).
`probe --mode h` therefore expects (8, readback) instead of (2, none); everything else is pscw.py's."""
import sys
from pathlib import Path

sys.dont_write_bytecode = True
_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(_DIR))
import ucase  # noqa: E402
import a8w  # noqa: E402


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    ucase.apply()
    import pscw
    original = pscw.bind

    def bind8(verb):
        lcpc, prem, fr = original(verb)
        a8w.widths(fr)
        a8w.patch_longh(lcpc.longc.longh)
        a8w.patch_siblong(prem)
        return lcpc, prem, fr
    pscw.bind = bind8
    pscw.probe = a8w.retag.retag(pscw.probe, [("else (OTHER_WIDTH, False)", "else (FINAL_WIDTH, True)", 1)])
    sys.argv[0] = str(_DIR / "pscw.py")
    return pscw.main(argv)


if __name__ == "__main__":
    raise SystemExit(main())
