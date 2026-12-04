"""prospective-siblings width attribution (zero Jasper, read-only): combined-width's cw_attrib.py, UNCHANGED and staged
beside this lane's tools, with ONE classification added. A conditional connected final <cell>/cfinal-<branch>/solve/
script.tcl is a final (8 jobs, start/end readback, one run per directory), like final-<branch>. The premise H queries
(sib-long-*/solve, job/phases/consumer-*) stay "other" at 2. Every other rule is cw_attrib's.

  cd <fp>/<worktree> && PYTHONPATH=.:src python3 -B - --ws <fp> --server-cell <cell> --tools <tools> < ps_attrib.py
"""
import sys
from pathlib import Path


def with_conditional_finals(cw_attrib):
    stock = cw_attrib.classify

    def classify(rel):
        parts = Path(rel).parts
        if len(parts) == 3 and parts[0].startswith("cfinal-") and parts[1] == "solve" and parts[2] == "script.tcl":
            return cw_attrib.FINAL
        return stock(rel)
    cw_attrib.classify = classify
    return cw_attrib


def main(argv):
    sys.path.insert(0, argv[argv.index("--tools") + 1])
    import cw_attrib
    return with_conditional_finals(cw_attrib).main(argv)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
