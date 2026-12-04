#!/usr/bin/env python3
"""Stage AK reader (client side, read only; zero Jasper, zero model).

  python3 -B stage-ak/tools/ak_show.py [jalr-6 jalr-7] --ssh-host eda-N    # per cell (default: both AK cells)
  python3 -B stage-ak/tools/ak_show.py ... --summary | --json
  python3 -B stage-ak/tools/ak_show.py --with-pc ...                        # also the PC-driven jalr cells
                                                                             # (stage-p rp-*-jalr-1/2, stage-ae jalr-5)

stage-ag/tools/ag_show.py is loaded unchanged (sha256 pinned in stage-ak/tools/pins.json; it loads stage-ae ae_show
unchanged): the same BH / M3 reading (determination stamps with --ssh-host, the m2c audit's recomputed credit) and the
same batch columns, on the layout "stage-ak" = (stage-ak, ak-g, ak-m2c, ak-c). Per cell: the driver (from the
global cell record), rounds requested / productive, helpers certified per batch, the end reason, RD and PC for BH and
M3 with the credited stage, and the M3 record's helpers_passed.
"""
import hashlib
import importlib.util
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
STAGE = HERE.parent
L = STAGE.parent
sys.dont_write_bytecode = True
CELLS = (("jalr", 6), ("jalr", 7))
PC_DRIVEN = {("jalr", 1): "stage-p", ("jalr", 2): "stage-p", ("jalr", 5): "stage-ae"}


def _load():
    pins = json.loads((HERE / "pins.json").read_text())
    p = L / "stage-ag" / "tools" / "ag_show.py"
    if hashlib.sha256(p.read_bytes()).hexdigest() != pins["stage-ag/tools/ag_show.py"]:
        raise SystemExit("ak_show.py refused: stage-ag/tools/ag_show.py is not the pinned bytes")
    spec = importlib.util.spec_from_file_location("ag_show_for_ak", p)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    m.ae_show.LAYOUTS["stage-ak"] = (STAGE, "ak-g", "ak-m2c", "ak-c")
    return m


ag_show = _load()
ae_show = ag_show.ae_show


def layout_of(c, d):
    return PC_DRIVEN.get((c, d), "stage-ak")


def driver_of(g, lay):
    if lay != "stage-ak":
        return "pc (table)"
    return (g or {}).get("driver") or ((g or {}).get("stage_ak") or {}).get("driver") or "-"


def row(c, d, host, colls):
    lay = layout_of(c, d)
    r = ae_show.cell_row(c, d, host, lay, colls[lay])
    sd, gp, mp, _ = ae_show.LAYOUTS[lay]
    g = ae_show.rj(sd / "tools-global" / "roots" / f"{c}-{d}" / "client" / "cells" / f"{gp}-{c}-{d}" / "cell.json")
    m = ae_show.rj(sd / "m2c" / "cells" / f"{mp}-{c}-{d}" / "m2c.json") or {}
    r["layout"], r["driver"] = lay, driver_of(g, lay)
    r["ag"] = ((g or {}).get("ag") or {}).get("summary") or {}
    r["helpers_passed"] = m.get("helpers_passed")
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
        (list(PC_DRIVEN) if "--with-pc" in args else []) + list(CELLS)
    colls = {lay: ae_show.collector(lay) for lay in {layout_of(c, d) for c, d in targets}}
    rows = [row(c, d, host, colls) for c, d in targets]
    if "--json" in args:
        print(json.dumps(rows, indent=1, sort_keys=True, default=str))
        return 0
    if not host:
        print("note: no --ssh-host: BH final times are call ends ('~'), not determination stamps")
    t = ae_show.cell_text
    print("%-8s %-10s %-9s %-11s %-11s | %-24s %-24s %-5s | %-24s %-24s %-5s | %s" % (
        "cell", "driver", "req/prod", "helpers/b", "end", "BH RD [stage]", "BH PC [stage]", "whole", "M3 RD [stage]",
        "M3 PC [stage]", "whole", "M3 helpers passed / not"))
    for x in rows:
        tag = f"{x['case']}-{x['draw']}"
        if not x["present"]["global"]:
            print("%-8s not started" % tag)
            continue
        a, fz = x["ag"], x["finals"]
        per = ",".join("%d" % len(ids) for _, _, ids in (a.get("certified_per_batch") or [])) or "-"
        end = (a.get("end") or {}).get("reason", "-") if isinstance(a.get("end"), dict) else "-"

        def cell(arm, o):
            v = fz[arm][o]
            return "%s [%s]" % (t(v), v["source"] or "-") if v["credited"] else t(v)
        hp = x.get("helpers_passed") or {}
        print("%-8s %-10s %-9s %-11s %-11s | %-24s %-24s %-5s | %-24s %-24s %-5s | %s / %s" % (
            tag, x["driver"].split(" ")[0] + ("*" if "override" in x["driver"] else ""),
            "%s/%s" % (a.get("requested", "-"), a.get("productive", "-")), per, end[:11],
            cell("BH", "RD"), cell("BH", "PC"), "yes" if x["whole"]["BH"] else "no",
            cell("M2", "RD"), cell("M2", "PC"), "yes" if x["whole"]["M2"] else "no",
            len(hp.get("passed") or []) if hp else "-", len(hp.get("not_passed") or []) if hp else "-"))
        if "--summary" not in args and a:
            print("         batch ends %s; end %s" % (a.get("end_t_per_batch"), a.get("end")))
    if any("override" in (x.get("driver") or "") for x in rows):
        print("* driver: rd (Stage AK override; table default pc)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
