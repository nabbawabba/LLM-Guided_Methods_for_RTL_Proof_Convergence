#!/usr/bin/env python3
"""Stage-3 mirror: byte copies of older tools under all8-rerun-2026-12-07/stage-3/m/<same relative path>.

Same scheme as stage-1/tools/mirror.py (the older launchers compute every path from their own file, so a copy at the
same relative path inside m/ reads and writes only inside m/). Two sources:

  * the stage-1 mirror (stage-1/m/<rel>): the shared all-8 chain (stage-p / -i / -u / -ae / report-evaluation tools,
    with stage-1's recorded width edits). A file taken from stage-1 must stay byte-equal to stage-1's current copy;
  * the project (boundary-rfram-2026-12-01/stage-ag|aj|ak/...): the cap-4 tools, never written.

A file already in m/ that differs from its source is refused unless it is listed in stage-3/m-edited.json (the
stage-3 edits, each recorded in stage-3/m-edits/<rel with / -> __>.diff).

  python3 -B mirror3.py add <relpath> [...]        # from the project (relative to the project root)
  python3 -B mirror3.py sync-stage1                # every file of stage-1/m (as stage-1/m-manifest.json lists it)
  python3 -B mirror3.py manifest                   # write stage-3/m-manifest.json
  python3 -B mirror3.py check                      # every mirrored file equals its source (edits: recorded)
"""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

HERE = Path(__file__).resolve().parent
STAGE3 = HERE.parent
ROOT = STAGE3.parent                         # all8-rerun-2026-12-07
PROJECT = ROOT.parent
M = STAGE3 / "m"
S1M = ROOT / "stage-1" / "m"
EDITS = STAGE3 / "m-edits"
EDITED_FILE = STAGE3 / "m-edited.json"


def edited():
    return set(json.loads(EDITED_FILE.read_text())) if EDITED_FILE.is_file() else set()


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def source_of(rel):
    """stage-1's mirror copy when stage-1 mirrors the file, else the project file."""
    s1 = S1M / rel
    return (s1, "stage-1") if s1.is_file() else (PROJECT / rel, "project")


def copy(rel, src=None, kind="project"):
    rel = Path(rel)
    if rel.is_absolute() or ".." in rel.parts:
        raise SystemExit(f"refused: {rel}")
    src = src or PROJECT / rel
    if not src.is_file() or (kind == "project" and src.resolve().is_relative_to(ROOT)):
        raise SystemExit(f"refused: {rel} ({src})")
    dst = M / rel
    if dst.exists():
        if dst.read_bytes() != src.read_bytes() and str(rel) not in edited():
            raise SystemExit(f"{rel}: the mirror copy differs from its source and is not a recorded edit")
        return "same"
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dst)
    if os.access(src, os.X_OK):
        dst.chmod(0o755)
    return "copied"


def sync_stage1():
    rels = sorted(str(p.relative_to(S1M)) for p in S1M.rglob("*") if p.is_file() and not p.is_symlink()
                  and "__pycache__" not in p.parts)
    out = {"copied": 0, "same": 0}
    for rel in rels:
        out[copy(rel, S1M / rel, "stage-1")] += 1
    return out


def record_edit(rel):
    """Write m-edits/<rel>.diff (source vs mirror copy) for a file listed in m-edited.json."""
    src, _ = source_of(rel)
    EDITS.mkdir(exist_ok=True)
    d = subprocess.run(["diff", "-u", str(src), str(M / rel)], capture_output=True, text=True).stdout
    (EDITS / (rel.replace("/", "__") + ".diff")).write_text(d)
    return len(d.splitlines())


def manifest():
    ed = edited()
    files = sorted(str(p.relative_to(M)) for p in M.rglob("*") if p.is_file() and not p.is_symlink()
                   and not ({"roots", "cells", "logs", "state", "con", "m2c", "rehearsal"} & set(p.relative_to(M).parts)))
    data = {}
    for f in files:
        src, kind = source_of(f)
        data[f] = {"sha256": sha(M / f), "source": kind, "source_sha256": sha(src) if src.is_file() else None,
                   "edited": f in ed}
    for f in ed:
        if f in data:
            record_edit(f)
    (STAGE3 / "m-manifest.json").write_text(json.dumps(data, indent=1, sort_keys=True) + "\n")
    return {"files": len(data), "from_stage1": sum(1 for d in data.values() if d["source"] == "stage-1"),
            "edited": sorted(f for f, d in data.items() if d["edited"])}


def check():
    bad = []
    for f, d in json.loads((STAGE3 / "m-manifest.json").read_text()).items():
        now = sha(M / f)
        src, kind = source_of(f)
        if now != d["sha256"]:
            bad.append(f"{f}: changed since the manifest")
        elif kind != d["source"]:
            bad.append(f"{f}: source moved from {d['source']} to {kind}")
        elif not d["edited"] and (not src.is_file() or now != sha(src)):
            bad.append(f"{f}: differs from its {kind} source")
        elif d["edited"] and src.is_file() and sha(src) != d["source_sha256"]:
            bad.append(f"{f}: its {kind} source changed since the edit was recorded")
    return bad


def main(argv):
    if not argv:
        raise SystemExit(__doc__)
    cmd, rest = argv[0], argv[1:]
    if cmd == "add":
        print(json.dumps([(r, copy(r)) for r in rest], indent=1))
    elif cmd == "sync-stage1":
        print(json.dumps(sync_stage1()))
    elif cmd == "manifest":
        print(json.dumps(manifest(), indent=1))
    elif cmd == "check":
        bad = check()
        print(json.dumps({"ok": not bad, "problems": bad}, indent=1))
        return 0 if not bad else 2
    else:
        raise SystemExit(__doc__)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
