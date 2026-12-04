#!/usr/bin/env python3
"""B2 BH branch: ONE longer direct proof of a naturally pending H of the root OR the child global run.

Thin wrapper of the unchanged role-study longh.py (staged beside it). Only differences: the cell area is the
mechanism-iteration area, `--run root|child` selects the global run, a child run is accepted (its P0 Jasper version
comes from the parent root's P0), and a child proof writes <cell>/long-child-<id>/ (root: <cell>/long-<id>/, as
longh). The script, checks and verdicts are longh's (the retained 60 s direct-proof script, only the limit line).

  PYTHONPATH=.:src python3 -B $T/longc.py run|audit --ws $WS --case bge --server-cell <cell> --driving pc \
      --run root|child --candidate <id> [--seconds <L>]
"""

import argparse
import sys
from pathlib import Path

sys.dont_write_bytecode = True
_DIR = Path(__file__).resolve().parent
_ROLE = _DIR.parent.parent.parent / "serv-role-study-2026-11-29" / "m2"      # local tests only
sys.path[:0] = [str(_DIR)]
sys.path.append(str(_ROLE))
import longh  # noqa: E402

fr = longh.fr
AREA = "artifacts/mechanism-iteration-20261130/m2"
longh.AREA = AREA                         # this process only: LongProof accepts cells of this area


def out_dir(server_cell, run, cid):
    return Path(server_cell) / (f"long-{cid}" if run == "root" else f"long-child-{cid}")


def version_from_root(server_cell):
    result, _ = fr.cti.reread(Path(server_cell) / "root" / "p0")
    return fr.native.jasper_version(result)


class LongRun(longh.LongProof):
    def __init__(self, args):
        super().__init__(args)
        self.run = args.run
        self.cell = self.server_cell / args.run
        self.out = out_dir(self.server_cell, args.run, args.candidate)
        self.report.update(run=args.run, out=str(self.out), diagnostic="mechanism-iteration B2 BH longer direct proof")

    def prepare(self):
        sg = fr.sg
        self.root, self.api = self.cell, sg.request_api()
        record, self.job = sg.checked(self.root, self.api)
        if ("parent" in record) != (self.run == "child"):
            raise fr.Refused("original", f"{self.run} is not a {'child' if self.run == 'child' else 'root'} global run")
        if fr.native.job_record(self.job)["case_id"] != longh.fsv.CASES[self.a.case]:
            raise fr.Refused("original", "job case differs")
        self.workspace = record["workspace"]
        self.version = version_from_root(self.server_cell)
        p0 = fr.cti.reread(self.server_cell / "root" / "p0")[0]
        self.helper, rev = longh.natural_pending(sg, self.job, self.workspace, self.root, self.cid, self.api)
        self.run_dirs = [Path(p0["run_dir"]), self.ws / "artifacts" / "runs" / str(rev["direct"].get("run_id"))]


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("mode", choices=("run", "audit"))
    p.add_argument("--ws", required=True)
    p.add_argument("--case", required=True, choices=sorted(longh.fsv.CASES))
    p.add_argument("--server-cell", required=True)
    p.add_argument("--driving", required=True, choices=("rd", "pc"))
    p.add_argument("--run", required=True, choices=("root", "child"))
    p.add_argument("--candidate", required=True)
    p.add_argument("--seconds", type=int)
    args = p.parse_args(argv)
    if args.mode == "run" and args.seconds is None:
        p.error("run needs --seconds")
    return LongRun(args).execute()


if __name__ == "__main__":
    raise SystemExit(main())
