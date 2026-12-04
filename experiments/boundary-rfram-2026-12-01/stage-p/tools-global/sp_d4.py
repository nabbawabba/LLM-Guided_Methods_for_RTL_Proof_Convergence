#!/usr/bin/env python3
"""Stage P technical-repeat wrapper (PROTOCOL.md amendment 2026-12-02 03:00 PST): sp.py, UNCHANGED bytes, with exactly
one more root, xori-4 (draw 4 = the single registered repeat of the technically invalid xori-3). In this process
only: sp.DRAWS += (4,), sp.ROOT_NAMES += ("xori-4",), sp.ROSTER -> roster-d4.json (= roster.json + xori-4).
Every sp.py command works as before (verify, check, stage, preflight, run, attrib, report); cells of roots 1..3 keep
auditing with plain sp.py.

  python3 -B sp_d4.py <cmd> --root xori-4 [--host eda-N]
"""
import importlib.util
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
_spec = importlib.util.spec_from_file_location("sp", HERE / "sp.py")
sp = importlib.util.module_from_spec(_spec)
sys.modules["sp"] = sp
_spec.loader.exec_module(sp)
REPEAT = "xori-4"
ROSTER_D4 = HERE / "roster-d4.json"


def roster_d4_problems():
    base, d4 = sp.load_json(HERE / "roster.json"), sp.load_json(ROSTER_D4)
    extra = {k: v for k, v in d4["cells"].items() if k not in base["cells"]}
    p = [] if {k: v for k, v in d4["cells"].items() if k in base["cells"]} == base["cells"] else \
        ["roster-d4.json changes an existing root"]
    if list(extra) != [REPEAT]:
        p.append(f"roster-d4.json adds {sorted(extra)}, not exactly [{REPEAT}]")
    return p


def bind_d4():
    sp.DRAWS = sp.DRAWS + (4,)
    sp.ROOT_NAMES = sp.ROOT_NAMES + (REPEAT,)
    sp.ROSTER = ROSTER_D4


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    p = roster_d4_problems()
    if p:
        print(json.dumps({"refused": p}, indent=1))
        return 2
    if "--root" not in argv or argv[argv.index("--root") + 1] != REPEAT:
        print(json.dumps({"refused": [f"sp_d4.py is only for --root {REPEAT}; use sp.py for draws 1..3"]}, indent=1))
        return 2
    bind_d4()
    marker = HERE / "roots" / REPEAT / "d4-wrapper.json"
    if not marker.exists():
        with marker.open("x") as f:
            f.write(json.dumps({"wrapper": "sp_d4.py", "wrapper_sha256": sp.sha(Path(__file__)),
                                "sp_sha256": sp.sha(HERE / "sp.py"), "roster_d4_sha256": sp.sha(ROSTER_D4)},
                               indent=1, sort_keys=True) + "\n")
    return sp.main(argv)


if __name__ == "__main__":
    raise SystemExit(main())
