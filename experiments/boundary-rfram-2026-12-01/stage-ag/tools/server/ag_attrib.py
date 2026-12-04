"""Stage AG width attribution (zero Jasper, read-only): combined-width's cw_attrib.py, UNCHANGED and staged beside the
tools, with the prospective-siblings classification (cfinal-<branch>/solve/script.tcl is a final) and the later capped
batches of the global batch cap:
  * batch<n>/h-proof-<id>/script.tcl is a screen (8 jobs, readback), like root|child/h-proof-<id>;
  * batch<n>/flow.json is checked like root and child (serv_global.checked, h_proof_jobs 8). cw_attrib.main's
    flow loop `("root", "child")` is re-compiled from its own source with the batch<n> directories present in the
    cell appended (exactly one literal replaced); nothing else in main changes.
Retries (root|child|batch<n>/retry), SSTs and gates stay "other" at 2 jobs.

  cd <fp>/<worktree> && PYTHONPATH=.:src python3 -B - --ws <fp> --server-cell <cell> --tools <tools> < ag_attrib.py
"""
import inspect
import re
import sys
import textwrap
from pathlib import Path

BATCH = re.compile(r"batch[2-6]")
LOOP = 'for name in ("root", "child"):'
LOOP_AG = ('for name in ("root", "child") + tuple(sorted(p.name for p in cell.iterdir() '
           'if p.is_dir() and AG_BATCH.fullmatch(p.name))):')


def extend(cw_attrib):
    stock = cw_attrib.classify

    def classify(rel):
        parts = Path(rel).parts
        if len(parts) == 3 and parts[0].startswith("cfinal-") and parts[1] == "solve" and parts[2] == "script.tcl":
            return cw_attrib.FINAL
        if len(parts) == 3 and BATCH.fullmatch(parts[0]) and parts[1].startswith("h-proof-") and \
                parts[2] == "script.tcl":
            return cw_attrib.SCREEN
        return stock(rel)
    cw_attrib.classify = classify
    src = textwrap.dedent(inspect.getsource(cw_attrib.main))
    if src.count(LOOP) != 1:
        raise SystemExit(f"ag_attrib: cw_attrib.main holds the flow loop {src.count(LOOP)} times, expected 1")
    cw_attrib.AG_BATCH = BATCH
    ns = {}
    exec(compile(src.replace(LOOP, LOOP_AG), "<ag_attrib re-compile of cw_attrib.main>", "exec"),
         cw_attrib.__dict__, ns)
    cw_attrib.main = ns["main"]
    return cw_attrib


def main(argv):
    sys.path.insert(0, argv[argv.index("--tools") + 1])
    import cw_attrib
    return extend(cw_attrib).main(argv)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
