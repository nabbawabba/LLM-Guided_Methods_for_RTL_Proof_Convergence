#!/usr/bin/env python3
"""Stage AG reader (client side, read only; zero Jasper, zero model).

  python3 -B stage-ag/tools/ag_show.py [CASE-DRAW ...] --ssh-host eda-N     # per cell (default: all eight)
  python3 -B stage-ag/tools/ag_show.py ... --summary --ssh-host eda-N
  python3 -B stage-ag/tools/ag_show.py ... --json

The BH and M3 times are Stage AE's reading exactly: stage-ae/tools/ae_show.py is loaded unchanged and its cell_row()
runs with the layout "stage-ag" = (stage-ag, ag-g, ag-m2c, ag-c) added to its LAYOUTS (so the Stage P collector row,
the BH determination stamps with --ssh-host, the m2c audit's recomputed M3 credit). Its "M2" columns are this stage's
M3 arm (rf_ram cut with the concurrently learned contract); its M2-if / reprove columns do not apply here.
Added columns from the global cell's record `ag` (summary): batches started / requested / productive, helpers
certified per batch, the case-clock end of each batch, the end reason; and whole case per arm (RD and PC both
credited by 1,800 s).
"""
import importlib.util
import json
from pathlib import Path
import sys

TOOLS = Path(__file__).resolve().parent
STAGE = TOOLS.parent
L = STAGE.parent
sys.dont_write_bytecode = True
_spec = importlib.util.spec_from_file_location("ae_show_for_ag", L / "stage-ae" / "tools" / "ae_show.py")
ae_show = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ae_show)
ae_show.LAYOUTS["stage-ag"] = (STAGE, "ag-g", "ag-m2c", "ag-c")
CASES, DRAWS = ("add", "sw", "xori", "bge"), (6, 7)


def ag_block(c, d):
    g = ae_show.rj(STAGE / "tools-global" / "roots" / f"{c}-{d}" / "client" / "cells" / f"ag-g-{c}-{d}" / "cell.json")
    return ((g or {}).get("ag") or {}).get("summary") or {}


def row(c, d, host, coll):
    r = ae_show.cell_row(c, d, host, "stage-ag", coll)
    r["ag"] = ag_block(c, d)
    if "finals" in r:
        r["whole"] = {arm: bool(r["finals"][arm]["RD"]["credited"] and r["finals"][arm]["PC"]["credited"])
                      for arm in ("BH", "M2")}
    return r


def main():
    args = sys.argv[1:]
    if args[:1] in (["-h"], ["--help"]):
        print(__doc__)
        return 0
    host = args[args.index("--ssh-host") + 1] if "--ssh-host" in args[:-1] else None
    plain = [a for a in args if not a.startswith("--") and a != host]
    targets = [(a.rsplit("-", 1)[0], int(a.rsplit("-", 1)[1])) for a in plain if "-" in a] or \
        [(c, d) for d in DRAWS for c in CASES]
    coll = ae_show.collector("stage-ag")
    rows = [row(c, d, host, coll) for c, d in targets]
    if "--json" in args:
        print(json.dumps(rows, indent=1, sort_keys=True, default=str))
        return 0
    if not host:
        print("note: no --ssh-host: BH final times are call ends ('~'), not determination stamps")
    t = ae_show.cell_text
    print("%-7s %-11s %-13s %-22s | %-12s %-12s %-5s | %-12s %-12s %-5s | %s" % (
        "cell", "req/prod", "helpers/batch", "batch ends", "BH RD", "BH PC", "whole", "M3 RD", "M3 PC", "whole", "end"))
    for x in rows:
        tag = f"{x['case']}-{x['draw']}"
        if not x["present"]["global"]:
            print("%-7s not started" % tag)
            continue
        a, fz = x["ag"], x["finals"]
        ends = ",".join("%s:%s" % (b, ae_show.f(e)) for b, e in (a.get("end_t_per_batch") or []))
        per = ",".join("%s:%d" % (b, len(ids)) for b, _, ids in (a.get("certified_per_batch") or []))
        end = (a.get("end") or {}).get("reason", "-") if isinstance(a.get("end"), dict) else a.get("end", "-")
        print("%-7s %-11s %-13s %-22s | %-12s %-12s %-5s | %-12s %-12s %-5s | %s" % (
            tag, "%s/%s" % (a.get("requested", "-"), a.get("productive", "-")),
            per or "-", ends or "-",
            t(fz["BH"]["RD"]), t(fz["BH"]["PC"]), "yes" if x["whole"]["BH"] else "no",
            t(fz["M2"]["RD"]), t(fz["M2"]["PC"]), "yes" if x["whole"]["M2"] else "no", end))
        if "--summary" not in args:
            print("        sources BH RD [%s] PC [%s]  M3 RD [%s] PC [%s]  M3 helpers imported %s dispatch %s limit %s" % (
                fz["BH"]["RD"]["source"] or "-", fz["BH"]["PC"]["source"] or "-", fz["M2"]["RD"]["source"] or "-",
                fz["M2"]["PC"]["source"] or "-", x["helpers"]["n"], ae_show.f(x["dispatch"]["m2"]),
                x["dispatch"]["m2_limit"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
