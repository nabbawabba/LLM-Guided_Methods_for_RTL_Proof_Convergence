#!/usr/bin/env python3
"""Run one unchanged frozen civ CLI with the SST driving target pinned to ONE original target.

Server tool (staged in $WS/artifacts/serv-role-study-20261129/tools/m2/, a directory without civ/):

  cd $WS/worktrees/flow-integration125 && PYTHONPATH=.:src python3 -B $T/shim.py --driving pc civ.serv_global sst ...

Why: the frozen serv_global picks the SST target as the first P0-pending target in
serv_hierarchy_native.DRIVING_ORDER = ("rd", "pc"). The study fixes the target per case (e.g. BGE PC while
RD may also be pending). Setting DRIVING_ORDER = (target,) in the process, before the module runs, makes
p0_state's `driving` that target when it is pending and None otherwise (then the frozen `sst` refuses; it never
falls back to the other target). Every process that re-derives the SST, bundle, gate or a helper identity must
use the same pin, otherwise the frozen checks refuse (the SST script digest depends on the target): fail closed.
No source file is changed; the pin is runtime state, recorded in <cell>/role-target.json.
"""

import runpy
import sys

TARGETS = ("rd", "pc")
# For scripts sent over stdin (audit_cell.py, helper_key): prepend prefix(target).
PREFIX = ("from civ import serv_hierarchy_native as _role_native\n"
          "_role_native.DRIVING_ORDER = ({target!r},)\n")


def prefix(target):
    if target not in TARGETS:
        raise ValueError(f"driving target must be one of {TARGETS}")
    return PREFIX.format(target=target)


def pin(target):
    if target not in TARGETS:
        raise ValueError(f"driving target must be one of {TARGETS}")
    from civ import serv_hierarchy_native as native
    native.DRIVING_ORDER = (target,)
    return native


def main(argv=None):
    argv = sys.argv[1:] if argv is None else list(argv)
    if len(argv) < 3 or argv[0] != "--driving" or argv[1] not in TARGETS or not argv[2].startswith("civ."):
        print("usage: shim.py --driving rd|pc civ.<module> [args...]", file=sys.stderr)
        return 2
    pin(argv[1])
    sys.argv = [argv[2]] + argv[3:]
    runpy.run_module(argv[2], run_name="__main__", alter_sys=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
