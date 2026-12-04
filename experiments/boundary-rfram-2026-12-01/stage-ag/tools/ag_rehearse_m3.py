#!/usr/bin/env python3
"""Stage AG rehearsal of the zero-helper M3 final on STORED state (no model call; one Jasper session, 8 jobs).

Input, read only: Stage AE cell sw-5, whose BH final listed no certified helper (ae-g-sw-5, shared final, root batch
empty) and whose M2-con driver therefore stopped with "the BH final's request lists no direct_global certificate"
(ae-m2c-sw-5). The learner cell is ae-c-sw-5 (two certified rf_ram contracts, RD credited by the learner).

The Stage AG waiter (ag_con.Waiter2AG, unchanged) runs its real wait_and_launch on that state with three
process-local substitutions: the global cell / learner ids and paths are ae-g-sw-5 / ae-c-sw-5 (rp_con.CON -> stage-ae/
con for reading); the case clock is shifted so that "now" is the global t0 + OFFSET (so the final gets
L = floor(1800 - offset - 25), about 125 s); the cut final writes to the rehearsal finals area. The record goes to
stage-ag/rehearsal/m2c/cells/agr-m2c-sw-5; afterwards audit_record_ag re-derives it (pure, local).

  python3 -B ag_rehearse_m3.py --host eda-N
"""
import argparse
import json
from pathlib import Path
import sys
import time

HERE = Path(__file__).resolve().parent
STAGE = HERE.parent
L = STAGE.parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(HERE))
import ag_con  # noqa: E402

OFFSET = 1650.0
AE = L / "stage-ae"
REH = STAGE / "rehearsal"
FINALS = "artifacts/boundary-rfram-20261201/stage-ag/rehearsal/finals-m2c"


class RehearsalWaiter(ag_con.Waiter2AG):
    def __init__(self, host, clock):
        super().__init__("sw", 6, host, clock=clock)
        rp = ag_con.rp_con
        e = json.loads((AE / "tools-global" / "roster.json").read_text())["cells"]["sw-5"]
        self.root = AE / "tools-global" / "roots" / "sw-5"
        self.gdir = self.root / "client" / "cells" / e["cell"]
        self.server_cell, self.gcell = f"{rp.fwl.WS}/{e['server_area']}/{e['cell']}", e["cell"]
        self.lcell, self.rid = "ae-c-sw-5", "agr-m2c-sw-5"
        self.rec_dir = REH / "m2c" / "cells" / self.rid

    def areas(self):
        return "artifacts/boundary-rfram-20261201/stage-ae/con/cells", FINALS


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--host", required=True)
    a = p.parse_args(argv)
    ag_con.bind()
    rp = ag_con.rp_con
    rp.rebind()
    rp.CON = AE / "con"                                            # read the stored learner (this process only)
    g = json.loads((AE / "tools-global" / "roots" / "sw-5" / "client" / "cells" / "ae-g-sw-5" / "cell.json").read_text())
    g0, start = rp.epoch(g["t0_utc"]), time.time()
    clock = lambda: g0 + OFFSET + (time.time() - start)            # noqa: E731
    (REH / "m2c" / "cells").mkdir(parents=True, exist_ok=True)
    w = RehearsalWaiter(a.host, clock)
    out = w.run()
    rec = json.loads((w.rec_dir / "m2c.json").read_text())
    fresh, guard = rp.read_learner(AE / "con" / "cells" / "ae-c-sw-5", AE / "con" / "runs" / "ae-c-sw-5")
    again, problems = ag_con.audit_record_ag(rec, g, fresh, guard)
    result = {"waiter": out, "rehearsal": {"offset_target": OFFSET, "clock": "global t0 + OFFSET + real elapsed",
                                           "label": "REHEARSAL on stored Stage AE sw-5 state; no model call"},
              "final": {k: (rec.get("final") or {}).get(k) for k in ("launched", "contract_only", "limit", "offset",
                                                                      "dispatch", "label", "returncode", "ssh_seconds",
                                                                      "command")},
              "report_status": ((rec.get("final") or {}).get("report") or {}).get("status"),
              "targets": ((rec.get("final") or {}).get("report") or {}).get("targets"),
              "imports": rec.get("imports"), "load_guard": rec.get("load_guard"), "final_host": rec.get("final_host"),
              "credit": rec.get("credit"), "audit_problems": problems,
              "audit_contract_only_accepted": again.get("contract_only_accepted"), "audit_credit": again.get("credit")}
    with (w.rec_dir / "rehearsal-audit.json").open("x") as f:
        f.write(json.dumps(result, indent=1, sort_keys=True, default=str) + "\n")
    print(json.dumps(result, indent=1, sort_keys=True, default=str))
    return 0 if not problems and (rec.get("final") or {}).get("launched") else 2


if __name__ == "__main__":
    raise SystemExit(main())
