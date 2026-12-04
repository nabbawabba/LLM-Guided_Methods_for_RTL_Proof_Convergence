"""Stage AQ server binding of the per-batch helper cap (this process only), imported first by bgcl8q.py / pscwq.py.

The frozen final and premise tools (pair_final, b2_final, bgcl8g, final_solve.select, fixed_retry, prem.py) select
each batch's helpers with `serv_global.MAX_HELPERS` (2). A Stage AQ cell runs every batch with the opt-in anomaly
listing, whose request cap is 4 (serv_global.ANOMALY_MAX_HELPERS = serv_helper_request.ANOMALY_CANDIDATES), and the
controller certifies up to 4 helpers per batch. So, before the frozen entry runs:

  * every global run of the --server-cell (root, child, batch2..6 that exist) must carry
    `anomaly_listing: every_anomaly` in its flow.json; otherwise the process stops (exit 2) and nothing runs;
  * serv_global.MAX_HELPERS must be the frozen 2 and ANOMALY_MAX_HELPERS 4; MAX_HELPERS is then set to 4.

serv_global's own checks already read the cap from each run's record (serv_global.max_helpers); the module value only
reaches the frozen tools. A call without --server-cell (--help, probe) gets the same binding with no cell check. One
JSON line goes to stderr (stdout stays the frozen tool's payload).
"""
import json
import sys
from pathlib import Path

FLAG = "every_anomaly"
FROZEN, CAP = 2, 4


def runs(cell):
    cell = Path(cell)
    return [d for d in [cell / "root", cell / "child"] + sorted(cell.glob("batch[2-6]")) if (d / "flow.json").is_file()]


def apply(argv):
    cell = argv[argv.index("--server-cell") + 1] if "--server-cell" in argv[:-1] else None
    checked = []
    if cell is not None:
        found = runs(cell)
        bad = [d.name for d in found if json.loads((d / "flow.json").read_bytes()).get("anomaly_listing") != FLAG]
        if not found or bad:
            sys.stderr.write(json.dumps({"aqcap": "refused", "cell": cell, "runs": [d.name for d in found],
                                         "without_anomaly_listing": bad}) + "\n")
            raise SystemExit(2)
        checked = [d.name for d in found]
    from civ import serv_global as sg
    if sg.MAX_HELPERS != FROZEN or getattr(sg, "ANOMALY_MAX_HELPERS", None) != CAP or sg.max_helpers({}) != FROZEN:
        sys.stderr.write(json.dumps({"aqcap": "refused", "max_helpers": sg.MAX_HELPERS,
                                     "anomaly_max_helpers": getattr(sg, "ANOMALY_MAX_HELPERS", None)}) + "\n")
        raise SystemExit(2)
    sg.MAX_HELPERS = sg.ANOMALY_MAX_HELPERS
    sys.stderr.write(json.dumps({"aqcap": "bound", "serv_global.MAX_HELPERS": sg.MAX_HELPERS, "cell": cell,
                                 "runs_checked": checked, "serv_global": str(Path(sg.__file__).resolve())}) + "\n")
    return sg
