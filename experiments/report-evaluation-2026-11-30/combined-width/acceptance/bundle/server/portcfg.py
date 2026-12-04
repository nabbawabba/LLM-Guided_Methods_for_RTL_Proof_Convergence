"""One portable config, shared by the client entry and the staged server helpers (stdlib only).

Client config (all keys required, nothing else):
  fp            absolute server workspace (shared EDA project root; holds cadencerc, references/cill-exp, artifacts/runs)
  host          ssh alias of the EDA host
  worktree      server worktree, relative to fp: a clean checkout of `commit`
  commit        full 40-hex Git commit of that worktree
  peer          absolute LOCAL clean checkout of the same commit (measured provider; preflight compares src/, prompts/)
  server_area   this lane's own directory, relative to fp (tools/ and one directory per cell)
  claude        absolute local path of the Claude CLI
  h_proof_jobs  2 (historical: flag absent) or 8 (`init --h-proof-jobs 8`; only the direct-H screen widens)
The server copy (portable.json, staged beside the helpers) holds only fp, worktree, commit, server_area, h_proof_jobs.
Paths may contain spaces; control characters, `..` and non-normalized forms are refused.
"""
import json
from pathlib import Path, PurePosixPath
import re

CLIENT_KEYS = ("fp", "host", "worktree", "commit", "peer", "server_area", "claude", "h_proof_jobs")
SERVER_KEYS = ("fp", "worktree", "commit", "server_area", "h_proof_jobs")
H_PROOF_JOBS = (2, 8)
CONTROL = re.compile(r"[\x00-\x1f\x7f]")


class ConfigError(SystemExit):
    pass


def _text(d, key):
    v = d[key]
    if not isinstance(v, str) or not v or CONTROL.search(v):
        raise ConfigError(f"config {key}: a non-empty string without control characters, not {v!r}")
    return v


def _posix(d, key, absolute):
    v = _text(d, key)
    p = PurePosixPath(v)
    if p.is_absolute() != absolute or ".." in p.parts or p.as_posix() != v or v.endswith("/") or (not absolute and v == "."):
        raise ConfigError(f"config {key}: a normalized {'absolute' if absolute else 'relative'} POSIX path, not {v!r}")
    return v


def validate(d, keys):
    if not isinstance(d, dict) or set(d) != set(keys):
        raise ConfigError(f"config: exactly the keys {sorted(keys)}, not {sorted(d) if isinstance(d, dict) else d!r}")
    _posix(d, "fp", True)
    _posix(d, "worktree", False)
    _posix(d, "server_area", False)
    if not re.fullmatch(r"[0-9a-f]{40}", _text(d, "commit")):
        raise ConfigError("config commit: the full 40-hex commit")
    if type(d["h_proof_jobs"]) is not int or d["h_proof_jobs"] not in H_PROOF_JOBS:
        raise ConfigError(f"config h_proof_jobs: the int 2 or 8, not {d['h_proof_jobs']!r}")
    area, wt = PurePosixPath(d["server_area"]), PurePosixPath(d["worktree"])
    if area.is_relative_to(wt) or wt.is_relative_to(area):
        raise ConfigError("config server_area and worktree must be disjoint (outputs never inside the clean checkout)")
    if "host" in keys and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", _text(d, "host")):
        raise ConfigError("config host: an ssh alias (letters, digits, . _ -; not starting with -)")
    for key in ("peer", "claude"):
        if key in keys and not Path(_text(d, key)).is_absolute():
            raise ConfigError(f"config {key}: an absolute local path")
    return d


def load(path, keys):
    return validate(json.loads(Path(path).read_bytes()), keys)


def server_view(cfg):
    return {k: cfg[k] for k in SERVER_KEYS}


def server_bytes(cfg):
    return (json.dumps(server_view(cfg), indent=1, sort_keys=True) + "\n").encode()


def guard_ws(cfg, argv):
    """A server helper's --ws must be the configured workspace (no other root is ever used)."""
    if "--ws" in argv and (argv.index("--ws") + 1 >= len(argv) or argv[argv.index("--ws") + 1] != cfg["fp"]):
        raise ConfigError(f"--ws is not the configured workspace {cfg['fp']}")
