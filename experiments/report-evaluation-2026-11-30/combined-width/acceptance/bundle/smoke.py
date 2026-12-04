#!/usr/bin/env python3
"""Zero-cost clean-room smoke of a BUILT bundle: no ssh, Jasper or model; nothing outside a temporary copy is run.

  python3 -I -B <bundle>/smoke.py

1. the bundle's MANIFEST.json (every file, nothing missing or extra, every sha256);
2. no credential-shaped text in any bundle file (this one included), after the scanner passes its own self-test
   on manufactured positive and negative strings;
3. a copy into a fresh temp directory whose path contains a space, away from any notebook tree;
4. `portable.py check` in that copy with a throwaway config (fake peer and claude, spaces in every path);
5. each offline test file in its own isolated interpreter (`python3 -I -B`, no PYTHON* env): the seven copied
   historical route tests (incl. true fork, shared final, grants) and tests/test_portable.py;
6. an import audit: importing the entry loads modules only from the copy or the standard library;
7. after one byte of a frozen file is changed, `portable.py check` refuses.
Exit 0 only if every step passes; one JSON report on stdout.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import sysconfig
import tempfile

BUNDLE = Path(__file__).resolve().parent
# Credential SHAPES, not bare prefixes: a key body, a full PEM private-key header, an assigned API key value, or a
# personal mail address. A pattern's own source text cannot match itself (it contains `[`, `\` or `]` where the
# shape needs key characters), so no file is exempt from the scan, including this one.
SECRETS = re.compile(rb"sk-ant-[A-Za-z0-9_-]{20,}"
                     rb"|-----BEGIN [A-Z ]*PRIVATE KEY-----"
                     rb"|ANTHROPIC_API_KEY\s*=\s*['\"]?[A-Za-z0-9_-]{16,}"
                     rb"|[A-Za-z0-9._%+-]+@(?:gmail|outlook|hotmail|yahoo|icloud)\.com"
                     rb"|[A-Za-z0-9._%+-]+@berkeley\.edu")


def scanner_self_test():
    """Manufactured strings (assembled at run time, so none is literal in this file) must split exactly."""
    k = "sk-" + "ant-"
    positive = [k + "api03-" + "Ab1_" * 10, "-----" + "BEGIN RSA PRIVATE KEY" + "-----",
                "ANTHROPIC_API_KEY" + ' = "' + "x" * 24 + '"', "first.last" + "@" + "gmail.com",
                "someone" + "@" + "berkeley.edu"]
    negative = [k, k + "short", "-----BEGIN PUBLIC KEY-----", "ANTHROPIC_API_KEY" + " = os.environ[name]",
                "user at gmail dot com", "fixture" + "@" + "invalid", SECRETS.pattern.decode()]
    return {"missed": [s for s in positive if not SECRETS.search(s.encode())],
            "false_hits": [s for s in negative if SECRETS.search(s.encode())]}
ENV = {k: v for k, v in os.environ.items() if not k.startswith("PYTHON")}


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def listing(root):
    return sorted(p.relative_to(root).as_posix() for p in Path(root).rglob("*")
                  if (p.is_file() or p.is_symlink()) and "__pycache__" not in p.parts)


def manifest_problems(root):
    manifest = json.loads((Path(root) / "MANIFEST.json").read_bytes())
    present = [r for r in listing(root) if r != "MANIFEST.json"]
    return sorted(set(present) ^ set(manifest)) + [r for r in manifest if r in present and sha(Path(root) / r) != manifest[r]]


def py(*args, cwd):
    return subprocess.run([sys.executable, "-I", "-B", *map(str, args)], capture_output=True, text=True, env=ENV, cwd=cwd)


def main():
    report, ok = {"bundle": str(BUNDLE)}, True
    report["manifest_problems"] = manifest_problems(BUNDLE)
    report["scanner_self_test"] = scanner_self_test()
    report["secret_hits"] = [r for r in listing(BUNDLE) if SECRETS.search((BUNDLE / r).read_bytes())]
    ok &= not report["manifest_problems"] and not report["secret_hits"]
    ok &= not report["scanner_self_test"]["missed"] and not report["scanner_self_test"]["false_hits"]
    room = Path(tempfile.mkdtemp(prefix="portable smoke "))
    copy = room / "bundle copy"
    shutil.copytree(BUNDLE, copy, ignore=shutil.ignore_patterns("__pycache__"))
    for p in copy.rglob("*"):
        if p.is_file():
            os.chmod(p, stat.S_IRUSR | stat.S_IWUSR | stat.S_IRGRP)
    peer, claude = room / "fake peer", room / "fake claude"
    (peer / "src" / "civ").mkdir(parents=True)
    (peer / "src" / "civ" / "measured_claude_provider.py").write_text("")
    claude.write_text("#!/bin/sh\nexit 1\n")
    os.chmod(claude, 0o700)
    config = room / "config.json"
    config.write_text(json.dumps({"fp": "/srv/shared eda/final project", "host": "eda-1",
                                  "worktree": "worktrees/clean checkout", "commit": "0" * 40, "peer": str(peer),
                                  "server_area": "artifacts/portable smoke/sw", "claude": str(claude), "h_proof_jobs": 8}))
    proc = py(copy / "portable.py", "check", "--config", config, "--outputs", room / "out dir", cwd=room)
    report["check"] = json.loads(proc.stdout) if proc.returncode == 0 else proc.stderr[-800:]
    ok &= proc.returncode == 0
    report["tests"] = {}
    for t in sorted(copy.rglob("test_*.py")):
        proc = py("-m", "unittest", "discover", "-s", t.parent, "-p", t.name, "-t", t.parent, cwd=room)
        report["tests"][t.relative_to(copy).as_posix()] = {"rc": proc.returncode, "tail": proc.stderr.strip().splitlines()[-1:]}
        ok &= proc.returncode == 0
    roots = [str(copy.resolve())] + [str(Path(sysconfig.get_paths()[k]).resolve()) for k in ("stdlib", "platstdlib")]
    audit = ("import json, sys\nsys.path.insert(0, sys.argv[1])\nimport portable\n"
             "roots = sys.argv[2:]\nfrom pathlib import Path\n"
             "print(json.dumps(sorted(str(Path(m.__file__).resolve()) for m in list(sys.modules.values())"
             " if getattr(m, '__file__', None) and not any(str(Path(m.__file__).resolve()).startswith(r) for r in roots))))")
    proc = py("-S", "-c", audit, copy, *roots, cwd=room)          # -S: no site-packages .pth imports
    report["foreign_modules"] = json.loads(proc.stdout) if proc.returncode == 0 else [proc.stderr[-800:]]
    ok &= proc.returncode == 0 and not report["foreign_modules"]
    frozen = next(copy.joinpath("frozen").rglob("launch_cell.py"))
    frozen.write_bytes(frozen.read_bytes() + b"\n")
    proc = py(copy / "portable.py", "check", "--config", config, "--outputs", room / "out dir", cwd=room)
    report["tampered_check_refused"] = proc.returncode != 0 and "manifest" in proc.stderr
    ok &= report["tampered_check_refused"]
    report["ok"] = bool(ok)
    shutil.rmtree(room, ignore_errors=True)
    print(json.dumps(report, indent=1, sort_keys=True, default=str))
    return 0 if ok else 2


if __name__ == "__main__":
    sys.exit(main())
