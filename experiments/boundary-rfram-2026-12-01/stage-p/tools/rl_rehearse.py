#!/usr/bin/env python3
"""Stage L rehearsal (DEVELOPMENT CONTROL, never scored, no model call): run lfs_l.py's cut final with imported
helpers on a SAVED Stage I BC cell from the Stage L worktree.

A saved cell re-derives only against the worktree it ran on, because its retained provider script names that
worktree's empty.init by absolute path. This wrapper therefore rebinds native.EMPTY_INIT, process-locally, to the
cell's original worktree file, after checking it is byte-identical to the Stage L worktree's; nothing else changes.
  cd <stage-l worktree> && PYTHONPATH=.:src python3 -B rl_rehearse.py --origin-worktree worktrees/rfram-stagei-11404b2 \
      -- run WS ri-bc-srai-1 --seconds 900 --final cut --jobs 8 --cell-area ... --out-area ... --worktree ... --commit ... \
      --imports-spec SPEC --offset F
"""
import argparse
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import lfs_l  # noqa: E402


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--origin-worktree", required=True)
    p.add_argument("rest", nargs=argparse.REMAINDER)
    a = p.parse_args()
    rest = a.rest[1:] if a.rest[:1] == ["--"] else a.rest
    ws = Path(rest[1]).resolve()
    origin = ws / a.origin_worktree / "benchmarks" / "pilot" / "serv_hierarchy" / "empty.init"
    frozen = lfs_l.base.frozen

    def patched():
        d = frozen()
        here = Path(d.native.EMPTY_INIT)
        if origin.read_bytes() != here.read_bytes():
            raise lfs_l.base.Refused("rehearsal", "origin empty.init differs from the Stage L worktree's")
        d.native.EMPTY_INIT = origin
        return d
    lfs_l.base.frozen = patched
    return lfs_l.main(rest)


if __name__ == "__main__":
    raise SystemExit(main())
