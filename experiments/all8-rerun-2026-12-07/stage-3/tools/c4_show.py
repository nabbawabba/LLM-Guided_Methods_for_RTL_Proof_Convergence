#!/usr/bin/env python3
"""Stage-3 reader (client side, read only; zero Jasper, zero model). The Stage AG reader (stage-ag/tools/ag_show.py)
on the stage-3 layout.

  python3 -B c4_show.py [UNIT ...] --ssh-host eda-N      # per unit (default: all 13, in dispatch order)
  python3 -B c4_show.py ... --summary --ssh-host eda-N
  python3 -B c4_show.py ... --json

BH and M3 times are Stage AE's reading exactly: the mirrored stage-ae/tools/ae_show.py (unchanged bytes) is loaded and
its cell_row() runs with two layouts added to its LAYOUTS, "c4-q" = (a8q-g, a8q-m2c, a8q-c) and "c4-k" = (a8k-g,
a8k-m2c, a8k-c), whose stage directories are stage-3/views/{q,k}/ (symlinks to tools-global/{q,k}, m2c, con), so the
Stage P collector row, the BH determination stamps (with --ssh-host) and the m2c audit's recomputed M3 credit are
read as in every earlier stage. Its "M2" columns are this stage's M3. Added from the global record `ag`: rounds
requested / productive, helpers certified per round, the case-clock end of each round, the end reason; whole case
per arm. Without --ssh-host the BH final times are call ends ('~'), not determination stamps, and are not results.
"""
import importlib.util
import json
import os
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
STAGE3 = HERE.parent
M = STAGE3 / "m"
AE_SHOW = M / "boundary-rfram-2026-12-01" / "stage-ae" / "tools" / "ae_show.py"
ORDER = ["add-31", "xori-31", "sw-31", "bge-31", "jalr-31", "add-32", "xori-32", "sw-32", "bge-32", "jalr-32",
         "bge-33", "bge-34", "bge-35"]
sys.dont_write_bytecode = True


def views():
    """stage-3/views/{q,k}/{tools-global,m2c,con} -> the stage-3 directories (created once, symlinks)."""
    for k in ("q", "k"):
        v = STAGE3 / "views" / k
        v.mkdir(parents=True, exist_ok=True)
        for name, target in (("tools-global", Path("..") / ".." / "tools-global" / k), ("m2c", Path("..") / ".." / "m2c"),
                             ("con", Path("..") / ".." / "con")):
            p = v / name
            if not p.is_symlink():
                os.symlink(target, p)
    return STAGE3 / "views"


def load_ae_show():
    spec = importlib.util.spec_from_file_location("ae_show_for_c4", AE_SHOW)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    v = views()
    m.LAYOUTS["c4-q"] = (v / "q", "a8q-g", "a8q-m2c", "a8q-c")
    m.LAYOUTS["c4-k"] = (v / "k", "a8k-g", "a8k-m2c", "a8k-c")
    return m


def layout(unit):
    return "c4-k" if unit.startswith("jalr-") else "c4-q"


def ag_block(ae_show, unit):
    k = "k" if unit.startswith("jalr-") else "q"
    g = ae_show.rj(STAGE3 / "tools-global" / k / "roots" / unit / "client" / "cells" / f"a8{k}-g-{unit}" / "cell.json")
    return ((g or {}).get("ag") or {}).get("summary") or {}


def row(ae_show, unit, host, colls):
    c, d = unit.rsplit("-", 1)
    lay = layout(unit)
    r = ae_show.cell_row(c, int(d), host, lay, colls[lay])
    r["unit"], r["driver"] = unit, ("rd (override)" if c == "jalr" else "table")
    r["ag"] = ag_block(ae_show, unit)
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
    units = [a for a in args if a in ORDER] or ORDER
    ae_show = load_ae_show()
    colls = {k: ae_show.collector(k) for k in ("c4-q", "c4-k")}
    rows = [row(ae_show, u, host, colls) for u in units]
    if "--json" in args:
        print(json.dumps(rows, indent=1, sort_keys=True, default=str))
        return 0
    if not host:
        print("note: no --ssh-host: BH final times are call ends ('~'), not determination stamps")
    t = ae_show.cell_text
    print("%-8s %-11s %-13s %-24s | %-12s %-12s %-5s | %-12s %-12s %-5s | %s" % (
        "unit", "req/prod", "helpers/rnd", "round ends", "BH RD", "BH PC", "whole", "M3 RD", "M3 PC", "whole", "end"))
    for x in rows:
        if not x["present"]["global"]:
            print("%-8s not started" % x["unit"])
            continue
        a, fz = x["ag"], x["finals"]
        ends = ",".join("%s:%s" % (b, ae_show.f(e)) for b, e in (a.get("end_t_per_batch") or []))
        per = ",".join("%s:%d" % (b, len(i)) for b, _, i in (a.get("certified_per_batch") or []))
        end = (a.get("end") or {}).get("reason", "-") if isinstance(a.get("end"), dict) else a.get("end", "-")
        print("%-8s %-11s %-13s %-24s | %-12s %-12s %-5s | %-12s %-12s %-5s | %s" % (
            x["unit"], "%s/%s" % (a.get("requested", "-"), a.get("productive", "-")), per or "-", ends or "-",
            t(fz["BH"]["RD"]), t(fz["BH"]["PC"]), "yes" if x["whole"]["BH"] else "no",
            t(fz["M2"]["RD"]), t(fz["M2"]["PC"]), "yes" if x["whole"]["M2"] else "no", end))
        if "--summary" not in args:
            print("         sources BH RD [%s] PC [%s]  M3 RD [%s] PC [%s]  M3 helpers imported %s dispatch %s limit %s"
                  % (fz["BH"]["RD"]["source"] or "-", fz["BH"]["PC"]["source"] or "-", fz["M2"]["RD"]["source"] or "-",
                     fz["M2"]["PC"]["source"] or "-", x["helpers"]["n"], ae_show.f(x["dispatch"]["m2"]),
                     x["dispatch"]["m2_limit"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
