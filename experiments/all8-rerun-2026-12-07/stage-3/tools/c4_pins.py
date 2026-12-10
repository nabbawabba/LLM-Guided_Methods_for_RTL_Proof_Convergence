#!/usr/bin/env python3
"""Write stage-3/tools/pins.json: sha256 of the stage-1 files the stage-3 tools compile, stage
or import, and of the mirrored stage-ag / stage-aj / stage-ak files they load. Also rewrites the mirrored stage-ag,
stage-aj and stage-ak pins.json files so that their own pin checks name the stage-3 mirror copies (recorded edits).

  python3 -B c4_pins.py write | show
"""
import hashlib
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
STAGE3 = HERE.parent
ROOT = STAGE3.parent
M = STAGE3 / "m"
B = "boundary-rfram-2026-12-01"
STAGE1 = ["stage-1/tools/a8_g.py", "stage-1/tools/a8_audit.py"] + [
    f"stage-1/tools/server/{n}" for n in ("a8w.py", "retag.py", "lccw8u.py", "pscw8u.py", "bgcl8a8u.py", "a8o.py",
                                         "lccw8v.py", "pscw8v.py", "bgcl8a8v.py")]
MIRROR = [f"{B}/stage-ag/tools/{n}" for n in ("ag_g.py", "ag_con.py", "pins.json", "server/bgcl8g.py",
                                               "server/ag_attrib.py", "server/agaudit_tail.py")] + \
         [f"{B}/stage-aj/tools/aj_con.py", f"{B}/stage-ak/tools/ak_g.py", f"{B}/stage-ak/tools/ak_con.py",
          f"{B}/stage-ak/tools/pins.json"]
# the old wrappers' own pins.json files: names relative to boundary-rfram-2026-12-01 (their L)
INNER = {"stage-ag/tools/pins.json": None, "stage-aj/tools/pins.json": None, "stage-ak/tools/pins.json": None}


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def inner_pins():
    """Re-pin the mirrored stage-ag / aj / ak pins.json entries to the stage-3 mirror bytes (same names)."""
    L = M / B
    out = {}
    for rel in INNER:
        p = L / rel
        old = json.loads(p.read_text())
        new = {n: sha(L / n) for n in old}
        if new != old:
            p.write_text(json.dumps(new, indent=1, sort_keys=True) + "\n")
        out[rel] = sorted(n for n in new if new[n] != old.get(n))
    return out


def main(argv):
    if argv[:1] != ["write"]:
        pins = json.loads((HERE / "pins.json").read_text()) if (HERE / "pins.json").is_file() else None
        print(json.dumps(pins, indent=1))
        return 0
    changed = inner_pins()
    pins = {"stage1": {n: sha(ROOT / n) for n in STAGE1}, "mirror": {n: sha(M / n) for n in MIRROR}}
    (HERE / "pins.json").write_text(json.dumps(pins, indent=1, sort_keys=True) + "\n")
    print(json.dumps({"inner_repinned": changed, "pins": pins}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
