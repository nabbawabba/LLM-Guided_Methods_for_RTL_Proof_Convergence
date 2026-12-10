"""All-8 rerun stage 2, server side (Python 3.9): civ.runner with the native width readback. No model call.

The stored server tools started `python3 -m civ.runner --jobs 8 ...` (no readback; the console's
proofgrid_max_jobs line was the evidence). This wrapper calls the same `civ.runner.run()` of the pinned worktree with
the same arguments and `width_readback=True`, so the run directory also holds Jasper's own proofgrid caps read back
after civ::limits and after the script (width-readback.txt, declared in manifest.json). The signal handling (SIGTERM ->
"interrupted", Jasper process group stopped, slot released) is run()'s own, unchanged. Only 8 engine jobs are accepted.

  cd <worktree> && PYTHONPATH=.:src python3 -B s2_runner.py --script S --label L --jobs 8 --timeout W \
      --workspace-root FP [--queue-timeout 300]
Prints the runner result (one JSON line, as civ.runner's main does); exit 0 iff the outcome is "completed".
"""
import argparse
import json
import sys

JOBS = 8


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--script", required=True)
    p.add_argument("--label", required=True)
    p.add_argument("--timeout", type=float, default=120)
    p.add_argument("--jobs", type=int, default=JOBS)
    p.add_argument("--queue-timeout", type=float, default=300)
    p.add_argument("--workspace-root", required=True)
    a = p.parse_args(argv)
    if a.jobs != JOBS:
        raise SystemExit("s2_runner.py runs at %d engine jobs only, not %d" % (JOBS, a.jobs))
    from civ import runner                      # the pinned worktree's module (cwd = worktree, PYTHONPATH=.:src)
    result = runner.run(a.script, a.label, a.timeout, a.jobs, a.workspace_root, a.queue_timeout, width_readback=True)
    print(json.dumps(result))
    return 0 if result["outcome"] == "completed" else 1


if __name__ == "__main__":
    sys.exit(main())
