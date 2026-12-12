#!/usr/bin/env python3
"""Stage-1 mirror: byte copies of the older stage tools under all8-rerun-2026-12-07/stage-1/m/<same relative path>.

The older launchers compute every path from their own file (HERE.parents[n]); a copy at the same relative path inside
m/ therefore reads and writes only inside m/. Sources are only read (never written). A file already in m/ that differs
from its source is refused unless it is listed in EDITED (the stage-1 width edits, each recorded in m-edits/*.diff).

  python3 -B mirror.py add <relpath> [<relpath> ...]     # copy files (relative to the project root)
  python3 -B mirror.py tree <reldir> [...]               # copy a directory's tool files (see SKIP rules)
  python3 -B mirror.py manifest                          # write m-manifest.json (sha256 of every mirrored file)
  python3 -B mirror.py check                             # every mirrored file equals its source (EDITED: recorded)
"""
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys

HERE = Path(__file__).resolve().parent
STAGE1 = HERE.parent
ROOT = STAGE1.parent                     # all8-rerun-2026-12-07
PROJECT = ROOT.parent
M = STAGE1 / "m"
SKIP_DIRS = {"cells", "logs", "runs", "client", "roots", "native", "full-raw-native", "first-native", "lanes",
             "__pycache__", "rehearsal", "state", "con", "m2c", "reprove", "preflight", "stamps", "figures"}
SKIP_SUFFIX = (".log", ".err", ".out", ".jsonl", ".vcd", ".tar", ".pyc", ".png", ".pdf")
MAX_BYTES = 2_000_000
EDITED = set(json.loads((STAGE1 / "m-edited.json").read_text())) if (STAGE1 / "m-edited.json").is_file() else set()


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def copy(rel):
    rel = Path(rel)
    src, dst = PROJECT / rel, M / rel
    if rel.is_absolute() or ".." in rel.parts or not src.is_file() or src.resolve().is_relative_to(ROOT):
        raise SystemExit(f"refused: {rel}")
    if dst.exists():
        if dst.read_bytes() != src.read_bytes() and str(rel) not in EDITED:
            raise SystemExit(f"{rel}: the mirror copy differs from its source and is not a recorded edit")
        return "same"
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dst)
    if os.access(src, os.X_OK):
        dst.chmod(0o755)
    return "copied"


def tree(reldir):
    out = []
    base = PROJECT / reldir
    for dirpath, dirnames, filenames in os.walk(base):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        for n in sorted(filenames):
            p = Path(dirpath) / n
            if n.endswith(SKIP_SUFFIX) or p.is_symlink() or p.stat().st_size > MAX_BYTES:
                continue
            out.append((str(p.relative_to(PROJECT)), copy(p.relative_to(PROJECT))))
    return out


def manifest():
    files = sorted(str(p.relative_to(M)) for p in M.rglob("*") if p.is_file() and not p.is_symlink()
                   and "roots" not in p.relative_to(M).parts)
    data = {f: {"sha256": sha(M / f), "source_sha256": sha(PROJECT / f) if (PROJECT / f).is_file() else None,
                "edited": f in EDITED} for f in files}
    (STAGE1 / "m-manifest.json").write_text(json.dumps(data, indent=1, sort_keys=True) + "\n")
    return {"files": len(data), "edited": sorted(f for f, d in data.items() if d["edited"])}


def check():
    bad = []
    for f, d in json.loads((STAGE1 / "m-manifest.json").read_text()).items():
        now = sha(M / f)
        if now != d["sha256"]:
            bad.append(f"{f}: changed since the manifest")
        elif not d["edited"] and now != d["source_sha256"]:
            bad.append(f"{f}: differs from its source")
    return bad


def main(argv):
    if not argv:
        raise SystemExit(__doc__)
    cmd, rest = argv[0], argv[1:]
    if cmd == "add":
        print(json.dumps([(r, copy(r)) for r in rest], indent=1))
    elif cmd == "tree":
        res = [x for r in rest for x in tree(r)]
        print(json.dumps({"copied": sum(1 for _, s in res if s == "copied"), "same": sum(1 for _, s in res if s == "same")}))
    elif cmd == "manifest":
        print(json.dumps(manifest()))
    elif cmd == "check":
        bad = check()
        print(json.dumps({"ok": not bad, "problems": bad}, indent=1))
        return 0 if not bad else 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
