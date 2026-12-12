"""Stage-1 write guard and read tracer (installed first by every stage-1 launcher).

* Any local open for writing, mkdir, rename, remove, symlink or chmod outside all8-rerun-2026-12-07/ raises
  PermissionError (exceptions: /dev/null and the process's temporary directory). Launchers therefore cannot write
  anywhere else locally; their server writes go only to paths the launcher builds under SERVER_ROOT, which
  `server_path_problems` checks on every remote command they build (see a8_g.py / a8_con.py).
* A read of a file under the project root but outside all8-rerun-2026-12-07/ is recorded in OUTSIDE (and printed at
  exit when A8_TRACE=1), so a launcher that still reads an older stage folder is visible. With A8_STRICT_READS=1 such a
  read raises instead.
"""
import atexit
import os
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]            # all8-rerun-2026-12-07
PROJECT = ROOT.parent
try:
    SITE_ROOT = os.environ.get("CIV_SITE_ROOT") or open(os.path.expanduser("~/.civ_site_root")).read().strip()
except OSError:
    SITE_ROOT = ""
if not SITE_ROOT.startswith("/"):
    raise SystemExit("set CIV_SITE_ROOT (or ~/.civ_site_root) to the absolute project root on the hosts")
SERVER_ROOT = SITE_ROOT + "/artifacts/all8-rerun-20261207"
TMP = Path(tempfile.gettempdir()).resolve()
OUTSIDE = []
_WRITE_EVENTS = {"os.mkdir", "os.rename", "os.remove", "os.rmdir", "os.symlink", "os.chmod", "os.truncate",
                 "shutil.copyfile", "shutil.rmtree", "os.link", "os.utime"}
_INSTALLED = []


def _path(p):
    if isinstance(p, int):
        return None
    try:
        return Path(os.fsdecode(p)).resolve()
    except (TypeError, ValueError, OSError):
        return None


def _allowed_write(p):
    return p is None or p == Path("/dev/null") or p.is_relative_to(ROOT) or p.is_relative_to(TMP)


def _hook(event, args):
    if event == "open":
        p, mode, flags = _path(args[0]), args[1], args[2]
        writing = (isinstance(mode, str) and any(c in mode for c in "wax+")) or (
            isinstance(flags, int) and flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_TRUNC))
        if writing and not _allowed_write(p):
            raise PermissionError(f"stage-1 guard: refusing to write {p} (outside {ROOT})")
        if not writing and p is not None and p.is_relative_to(PROJECT) and not p.is_relative_to(ROOT):
            if os.environ.get("A8_STRICT_READS") == "1":
                raise PermissionError(f"stage-1 guard: read outside the stage-1 root: {p}")
            OUTSIDE.append(str(p))
    elif event in _WRITE_EVENTS:
        for a in args[:2]:
            if isinstance(a, (str, bytes, os.PathLike)):
                p = _path(a)
                if not _allowed_write(p):
                    raise PermissionError(f"stage-1 guard: refusing {event} on {p} (outside {ROOT})")


def install():
    if _INSTALLED:
        return
    sys.addaudithook(_hook)
    _INSTALLED.append(True)
    if os.environ.get("A8_TRACE") == "1":
        atexit.register(lambda: sys.stderr.write("A8_OUTSIDE_READS " + repr(sorted(set(OUTSIDE))) + "\n"))


def server_path_problems(text, allowed=(SERVER_ROOT,)):
    """Absolute final_project paths in a remote command that are written to must be under the stage-1 server root;
    reads elsewhere (worktree, cadencerc, runs) are named in READ_OK."""
    import re
    fp = SITE_ROOT
    bad = []
    for m in re.finditer(re.escape(fp) + r"/artifacts/[^\s'\"]*", text):
        path = m.group(0)
        if not any(path.startswith(a) for a in allowed) and not path.startswith(fp + "/artifacts/runs"):
            bad.append(path)
    return bad
