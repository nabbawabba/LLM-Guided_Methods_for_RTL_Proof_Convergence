"""All-8 rerun, stage 1: width patches for the server tools whose engine width was hard-coded at 2 (this process only).

Each patch re-compiles the function's OWN source with exactly the listed literal replacements (retag.py, counts
checked), in its own module namespace:
  longh.check            BH long direct continuation (and its re-derivation in every final / audit process):
                         manifest engine_jobs == fr.FINAL_JOBS instead of 2, plus the native width readback
                         (serv_cti.width_problems) when the run declares one
  prem.SibLong.check     the premise BH query (fresh-sibling `bh` verb): the same two changes
widths(fr)               fixed_retry FINAL_JOBS 8 + WIDTH_READBACK (the final wrappers' two settings) for the long and
                         premise H proofs, which otherwise ran at fixed_retry's default 2.
The M2 cut query of the premise route and the stock Q=H loop are native phases of the job: they run at the job's
`engine_jobs` (serv_hierarchy_native start --engine-jobs 8), with no patch here.
"""
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import retag  # noqa: E402

WIDTH = 8
LONGH = [('manifest.get("engine_jobs") != 2', 'manifest.get("engine_jobs") != fr.FINAL_JOBS', 1),
         ('"run manifest is not bound to this script, label, jobs 2 and watchdog"',
          'f"run manifest is not bound to this script, label, jobs {fr.FINAL_JOBS} and watchdog"', 1),
         ('    events = result.get("events") or []\n    for name, fn in',
          '    if manifest.get("width_readback") or fr.WIDTH_READBACK:\n'
          '        problems += cti.width_problems(result, manifest, fr.FINAL_JOBS)\n'
          '    events = result.get("events") or []\n    for name, fn in', 1)]
SIBLONG = [('manifest.get("engine_jobs") != 2', 'manifest.get("engine_jobs") != fr.FINAL_JOBS', 1),
           ('"run manifest is not bound to this script, label, jobs 2 and watchdog"',
            'f"run manifest is not bound to this script, label, jobs {fr.FINAL_JOBS} and watchdog"', 1),
           ('events = result.get("events") or []\nfor name, fn in',
            'if manifest.get("width_readback") or fr.WIDTH_READBACK:\n'
            '    problems += cti.width_problems(result, manifest, fr.FINAL_JOBS)\n'
            'events = result.get("events") or []\nfor name, fn in', 1)]
STATE = {}


def patch_longh(longh):
    if getattr(longh.check, "__stage_u_retag__", None):
        return
    longh.check = retag.retag(longh.check, LONGH)
    STATE["longh"] = True


def patch_siblong(prem):
    if getattr(prem.SibLong.check, "__stage_u_retag__", None):
        return
    # SibLong.check is a method: dedented source starts with "def check(self, ...)"; its body lines carry 4 spaces
    reps = [(a.replace("\n", "\n    "), b.replace("\n", "\n    "), n) for a, b, n in SIBLONG]
    prem.SibLong.check = retag.retag(prem.SibLong.check, reps)
    STATE["siblong"] = True


def widths(fr):
    if (getattr(fr, "FINAL_JOBS", None), getattr(fr, "WIDTH_READBACK", None)) not in ((2, False), (WIDTH, True)):
        raise SystemExit("fixed_retry.py is not the generated fresh-width copy")
    fr.FINAL_JOBS, fr.WIDTH_READBACK = WIDTH, True
    STATE["widths"] = (fr.FINAL_JOBS, fr.WIDTH_READBACK)


def summary():
    return dict(STATE)
