"""The fresh-width feature pin (fwpin.json beside this file; READY.md step 1 writes the commit once it exists)."""
import json
from pathlib import Path
import re

PIN = json.loads((Path(__file__).resolve().parent / "fwpin.json").read_text())
BASE, BRANCH, WORKTREE, COMMIT, AREA = (PIN[k] for k in ("base", "branch", "worktree", "commit", "area"))
SET = bool(re.fullmatch(r"[0-9a-f]{40}", COMMIT))


def require():
    if not SET:
        raise SystemExit("fwpin.json has no feature-pin commit yet (READY.md step 1)")
    return PIN
