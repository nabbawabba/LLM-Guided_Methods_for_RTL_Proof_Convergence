"""All-8 rerun, stage 2 (RQ4: BH-S and BH-S+ on the stage-1 draws): shared constants and the write guard (client side).
Nothing happens at import.

Every server path a stage-2 tool writes to must lie under SERVER_AREA (FP/artifacts/all8-rerun-20261207/stage-2);
`guard()` refuses anything else. The only writes outside it are the core's own: civ.runner run directories under
FP/artifacts/runs and the shared gate FP/.jasper-run-slots (both written by every stage of the project).
"""
import os
from pathlib import Path, PurePosixPath

HERE = Path(__file__).resolve().parent                    # all8-rerun-2026-12-07/stage-2/tools
STAGE = HERE.parent                                       # all8-rerun-2026-12-07/stage-2
RERUN = STAGE.parent                                      # all8-rerun-2026-12-07
W = RERUN.parent                                          # the research workspace
OLD = W / "boundary-rfram-2026-12-01"                     # read only (stored stages)
STAGE1 = RERUN / "stage-1"                                # read only (the stage-1 records)
PEER = RERUN / "client"                                   # clean clone of the core at COMMIT (provider, replay)
SSH_BIN = OLD / "stage-z" / "bin"                         # keep-alive ssh wrapper (read only, put first on PATH)

try:
    FP = os.environ.get("CIV_SITE_ROOT") or open(os.path.expanduser("~/.civ_site_root")).read().strip()
except OSError:
    FP = ""
if not FP.startswith("/"):
    raise SystemExit("set CIV_SITE_ROOT (or ~/.civ_site_root) to the absolute project root on the hosts")
ROOT = FP + "/artifacts/all8-rerun-20261207"
SERVER_AREA = ROOT + "/stage-2"
SERVER_TOOLS = SERVER_AREA + "/tools"
SERVER_BHS = SERVER_AREA + "/bhs"
WORKTREE = "worktrees/all8-rerun-20261207"
COMMIT = "b5c24768abec192d45da6302544593adfd7031ba"
CIV_TCL_SHA = "8773f23a1f72cdcd57c36f0273b7a58ba02edd155f6add4b8d781092f13ae59d"
STAGE1_SERVER = ROOT + "/stage-1"

CASES9 = ["add", "xori", "srai", "jalr", "sw", "bge", "andi", "sb", "slt"]
DRIVERS = {"add": "rd", "xori": "rd", "srai": "rd", "jalr": "pc", "sw": "pc", "bge": "pc", "andi": "rd", "sb": "pc",
           "slt": "rd"}
DRAWS = (22, 23, 24, 25, 26, 27)      # stage-1 draws: 22-24 RQ1 (BH + M3), 25-27 BH-only (a8_gb.py, series "bh-only")
VOID_DRAWS = (21,)                     # draw 21 void (stage-1 tool fault: finals refused); refused by every verb
TS = (450, 600)
JOBS = 8                                                  # every Jasper call of this series
LABEL = "a8s2"                                            # prefix of every runner label this stage chooses
LIMIT = 1800.0


class Refused(SystemExit):
    pass


def guard(path):
    """The server path if it lies under SERVER_AREA, else refuse (raise)."""
    p = PurePosixPath(str(path))
    if ".." in p.parts or not str(p).startswith(SERVER_AREA + "/"):
        raise Refused("refused: server write outside %s: %s" % (SERVER_AREA, p))
    return str(p)


# Registered technical repeats used in place of an invalid stage-1 cell (the only substitutions allowed). The draw
# keeps its own id; the repeat's root, record and helpers stand in for the replaced root everywhere in stage 2.
SUBSTITUTES = {
    (25, "slt"): {"root": "slt-28", "root_draw": 28, "replaces": "slt-25",
                  "registration": STAGE1 / "tools-global" / "registration-slt-28.json"},
}
# Draws whose gather outputs were written before the December 8 change; their gather format is kept as it was.
LEGACY_GATHER_DRAWS = (22, 23, 24)


def stage1_root(d, case):
    """(root name, root draw id) whose record stands for instruction `case` of draw d."""
    sub = SUBSTITUTES.get((d, case))
    return (sub["root"], sub["root_draw"]) if sub else ("%s-%d" % (case, d), d)


def stage1_cell_dir(d, case):
    """Local record of the stage-1 BH global cell (INTERFACE.md); a registered repeat stands in where listed."""
    root, rd = stage1_root(d, case)
    return STAGE1 / "tools-global" / "roots" / root / "client" / "cells" / ("a8-g-%s-%d" % (case, rd))


def c_cell_id(draw, case, T=600, lanes=1):
    return "s2c-d%d-%s%s%s" % (draw, "" if T == 600 else "t%d-" % T, case, "" if lanes == 1 else "-l2")


def bhs_id(draw, T, case):
    return "S-d%d-T%d-%s" % (draw, T, case)
