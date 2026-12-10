"""Stage-3 write guard (installed first by every stage-3 entry that can write or launch). Same scheme as
stage-1/tools/a8guard.py, narrowed to this stage:

* local: any open for writing, mkdir, rename, remove, symlink, chmod ... outside all8-rerun-2026-12-07/stage-3/ raises
  PermissionError (exceptions: /dev/null and the process's temporary directory);
* server: every subprocess command line is scanned for absolute final_project/artifacts/ paths; any path that is not
  under artifacts/all8-rerun-20261207/stage-3/ or artifacts/runs/ (the core's native run store) raises
  PermissionError before the process starts. So no stage-3 process can name, let alone write, an older artifact
  directory or another all-8 stage's area. (Reads of older stored data in the rehearsal are local reads.)
"""
import os
from pathlib import Path
import re
import sys
import tempfile

STAGE3 = Path(__file__).resolve().parents[1]                     # all8-rerun-2026-12-07/stage-3
try:
    FP = os.environ.get("CIV_SITE_ROOT") or open(os.path.expanduser("~/.civ_site_root")).read().strip()
except OSError:
    FP = ""
if not FP.startswith("/"):
    raise SystemExit("set CIV_SITE_ROOT (or ~/.civ_site_root) to the absolute project root on the hosts")
SERVER_ROOT = FP + "/artifacts/all8-rerun-20261207/stage-3"
SERVER_OK = (SERVER_ROOT + "/", SERVER_ROOT, FP + "/artifacts/runs/", FP + "/artifacts/runs")
TMP = Path(tempfile.gettempdir()).resolve()
ART = re.compile(re.escape(FP) + r"/artifacts(?:/[^\s'\"\\;|&)]*)?")
_WRITE_EVENTS = {"os.mkdir", "os.rename", "os.remove", "os.rmdir", "os.symlink", "os.chmod", "os.truncate",
                 "shutil.copyfile", "shutil.rmtree", "os.link", "os.utime", "shutil.copytree", "shutil.move"}
_DEST_ONLY = {"shutil.copytree", "shutil.copyfile", "os.symlink", "os.link"}
_INSTALLED = []


def _path(p):
    if isinstance(p, int):
        return None
    try:
        return Path(os.fsdecode(p)).resolve()
    except (TypeError, ValueError, OSError):
        return None


def allowed_write(p):
    return p is None or p == Path("/dev/null") or p.is_relative_to(STAGE3) or p.is_relative_to(TMP)


def server_path_problems(text):
    """Absolute final_project/artifacts paths in a command that are not in the stage-3 area or the run store."""
    bad = []
    for m in ART.finditer(text):
        path = m.group(0).rstrip("/")
        if path != SERVER_ROOT and not path.startswith(SERVER_ROOT + "/") and \
                path != FP + "/artifacts/runs" and not path.startswith(FP + "/artifacts/runs/"):
            bad.append(m.group(0))
    return bad


def _cmd_text(args):
    if isinstance(args, (str, bytes, os.PathLike)):
        return os.fsdecode(args)
    try:
        return " ".join(os.fsdecode(a) for a in args)
    except TypeError:
        return str(args)


def _hook(event, args):
    if event == "open":
        p, mode, flags = _path(args[0]), args[1], args[2]
        writing = (isinstance(mode, str) and any(c in mode for c in "wax+")) or (
            isinstance(flags, int) and flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_TRUNC))
        if writing and not allowed_write(p):
            raise PermissionError(f"stage-3 guard: refusing to write {p} (outside {STAGE3})")
    elif event in _WRITE_EVENTS:
        # copy/link events read their first argument (source / link target) and write only the second; rename and
        # move also remove the source, so both arguments are checked for those.
        checked = args[1:2] if event in _DEST_ONLY else args[:2]
        for a in checked:
            if isinstance(a, (str, bytes, os.PathLike)):
                p = _path(a)
                if not allowed_write(p):
                    raise PermissionError(f"stage-3 guard: refusing {event} on {p} (outside {STAGE3})")
    elif event == "subprocess.Popen":
        bad = server_path_problems(_cmd_text(args[1]))
        if bad:
            raise PermissionError(f"stage-3 guard: a command names server artifact paths outside {SERVER_ROOT}: {bad}")


def install():
    if _INSTALLED:
        return
    sys.addaudithook(_hook)
    _INSTALLED.append(True)
