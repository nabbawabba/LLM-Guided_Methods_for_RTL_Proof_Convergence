#!/usr/bin/env python3
"""Stage P real-time M2-con waiter, version 2 (PROTOCOL.md amendment 2026-12-02). rp_con.py is NOT changed (cells
launched with it keep auditing against its bytes); this file subclasses its Waiter and changes only how F is seen.

Defect of v1: the 1 s `[ -s request.json ]` poll ran on the waiter's own host (the cut-final host). The home directory is NFS
v4.2 with default attribute caching (acdirmin 30 s, acdirmax 60 s): a host that has looked up a name in a directory
keeps the negative answer until the directory's cached attributes expire, so files written on the BH host became
visible 14-30 s late in a zero-Jasper test, and F was seen 24-50 s late in sw-1 and add-1.

v2:
  * the poll runs on the BH final's host (DISPATCHED.json host; the writer of request.json / base-script.tcl) and
    does `ls -a` of the cell and the final directory before every test (a READDIR revalidates the directory, so a
    cached negative entry cannot hide the file); it also prints the files' mtime (writer-side), logged as F_file;
  * before the imports re-verification and the cut final on the other host, the same `ls -a` revalidation runs on
    that host until both files are visible there (<= 60 s, logged as final_host_visible_after);
  * the record directory carries waiter.json {"waiter": "v2", sha256 of this file and of rp_con.py}. A cell without
    waiter.json was launched with v1. Audit, final-check and ids are rp_con.py's, unchanged.

  python3 -B rp_m2c2.py m2c --case C --draw d --host eda-B [--allow-same-host]
"""
import argparse
import json
from pathlib import Path
import shlex
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import rp_con  # noqa: E402

VERSION = "v2"
VISIBLE_WINDOW = 60.0


def poll_cmd2(server_cell, window=rp_con.POLL_WINDOW):
    q = shlex.quote
    tests = "; ".join(
        f"ls -a {q(server_cell + '/' + d)} >/dev/null 2>&1; "
        f"if [ -s {q(server_cell + '/' + d + '/request.json')} ] && "
        f"[ -s {q(server_cell + '/' + d + '/base-script.tcl')} ]; then echo @@{d}; "
        f"cat {q(server_cell + '/' + d + '/request.json')}; echo; "
        f"echo @@mtime $(date -r {q(server_cell + '/' + d + '/request.json')} +%s.%N) "
        f"$(date -r {q(server_cell + '/' + d + '/base-script.tcl')} +%s.%N); exit 0; fi" for d in rp_con.FINAL_DIRS)
    return (f"for i in $(seq 1 {int(window)}); do ls -a {q(server_cell)} >/dev/null 2>&1; {tests}; "
            f"sleep {rp_con.POLL_SECONDS}; done; echo @@none")


def split_mtime(stdout):
    """(stdout in the v1 shape '@@dir\\n<json>', [request mtime, base mtime] or None)."""
    lines = (stdout or "").rstrip("\n").split("\n")
    if lines and lines[-1].startswith("@@mtime "):
        try:
            return "\n".join(lines[:-1]) + "\n", [float(x) for x in lines[-1].split()[1:3]]
        except ValueError:
            return "\n".join(lines[:-1]) + "\n", None
    return stdout, None


def visible_cmd(server_cell, final_dir, window=VISIBLE_WINDOW):
    q = shlex.quote
    d = server_cell + "/" + final_dir
    return (f"s=$(date +%s.%N); for i in $(seq 1 {int(window * 10)}); do ls -a {q(server_cell)} >/dev/null 2>&1; "
            f"ls -a {q(d)} >/dev/null 2>&1; if [ -s {q(d + '/request.json')} ] && [ -s {q(d + '/base-script.tcl')} ]; "
            f"then echo @@visible $s $(date +%s.%N); exit 0; fi; sleep 0.1; done; echo @@not_visible $s $(date +%s.%N)")


class Waiter2(rp_con.Waiter):
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self._remote = self.remote
        self.remote = self.routed

    def bh_host(self):
        return (rp_con.read_json(self.root / "DISPATCHED.json") or {}).get("host")

    def log(self, **row):
        if row.get("event") == "claimed":
            row.update(waiter=VERSION, poll_host=self.bh_host())
            with (self.rec_dir / "waiter.json").open("x") as f:
                f.write(json.dumps({"waiter": VERSION, "poll_host": self.bh_host(), "final_host": self.host,
                                    "wrapper_sha256": rp_con.sha(__file__), "rp_con_sha256": rp_con.sha(rp_con.__file__),
                                    "created_utc": rp_con.utc_now()}, indent=1, sort_keys=True) + "\n")
        super().log(**row)

    def routed(self, host, cmd, stdin=None, timeout=300):
        if cmd != rp_con.poll_cmd(self.server_cell):
            return self._remote(host, cmd, stdin=stdin, timeout=timeout)
        out = self._remote(self.bh_host(), poll_cmd2(self.server_cell), timeout=timeout)
        stdout, mt = split_mtime(out.get("stdout"))
        out = dict(out, stdout=stdout)
        name, _ = rp_con.parse_poll(stdout)
        if name:
            seen = self.clock()
            row = {"event": "F_file", "final_dir": name, "poll_host": self.bh_host(), "mtime_epoch": mt}
            if mt and self.g0 is not None:
                row.update(F_file=max(mt) - self.g0, lateness=seen - max(mt))
            vis = self._remote(self.host, visible_cmd(self.server_cell, name), timeout=VISIBLE_WINDOW + 120)
            parts = (vis.get("stdout") or "").split()
            row["final_host"] = self.host
            row["final_host_visible"] = bool(parts) and parts[0] == "@@visible"
            try:
                row["final_host_visible_after"] = float(parts[2]) - float(parts[1])
            except (IndexError, ValueError):
                row["final_host_visible_after"] = None
            self.log(**row)
            if not row["final_host_visible"]:
                raise RuntimeError(f"{name} files not visible on the final host {self.host} within {VISIBLE_WINDOW} s")
        return out


def m2c(case, draw, host, allow_same_host=False):
    rp_con.rebind()
    rp_con.fwl.fwpin.require()
    if None in {rp_con.sha(p) for p in rp_con.STAGED.values()}:
        raise SystemExit("staged tool missing")
    return Waiter2(case, draw, host, allow_same_host).run()


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("m2c")
    s.add_argument("--case", required=True, choices=sorted(rp_con.ri.DRIVER))
    s.add_argument("--draw", type=int, required=True, choices=rp_con.DRAWS)
    s.add_argument("--host", required=True)
    s.add_argument("--allow-same-host", action="store_true")
    a = p.parse_args(argv)
    out = m2c(a.case, a.draw, a.host, a.allow_same_host)
    print(json.dumps(out, indent=1, sort_keys=True, default=str))
    return 3 if out.get("refused") else 0


if __name__ == "__main__":
    raise SystemExit(main())
