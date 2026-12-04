#!/usr/bin/env python3
"""Stage AQ reader (client side, read only; zero Jasper, zero model).

  python3 -B stage-aq/tools/aq_show.py [bge-11 ...] --ssh-host eda-N      # per cell (default: all seven, launch order)
  python3 -B stage-aq/tools/aq_show.py ... --summary | --json

BH times are Stage AE / AG's reading exactly: stage-ag/tools/ag_show.py is loaded unchanged (sha256 pinned in
stage-aq/tools/pins.json; it loads stage-ae ae_show unchanged) and ae_show.cell_row() runs on the layout "stage-aq" =
(stage-aq, aq-g, -, -). RD / PC are seconds on the case clock at their determination stamp (with --ssh-host; without
it, call ends marked '~'), with the credited stage. Stage AQ runs no M3 arm; those columns are not printed.

Per cell, from the global cell record and its local turn files:
  driver, rounds requested / productive, end reason;
  per round: candidates proposed / gate-eligible / certified (record ag.batches);
  PC-low-bit: whether a CERTIFIED helper constrains the PC's low bits, and which round, with Stage AP's classifier
  (stage-ap/tools/ap_server.py: low_bit_forms, the Stage AO / AP class: selects touching bits 0-1 of a PC-like name,
  & with 1..3 or a mask clearing only the low bits, % 2/4, << 30/31, also on pc +/- literal); also how many PROPOSED
  candidates are of that class;
  whole: RD and PC both credited by 1,800 s.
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
ORDER = ("bge-11", "jalr-8", "bge-12", "jalr-9", "bge-13", "sw-8", "add-8")
TURN = {1: "h", 2: "h2"}                                        # local turn-file prefix by round; later rounds h<n>


def _load(name, rel, pin_key=None):
    p = L / rel
    if pin_key:
        pins = json.loads((HERE / "pins.json").read_text())
        if hashlib.sha256(p.read_bytes()).hexdigest() != pins[pin_key]:
            raise SystemExit(f"aq_show.py refused: {rel} is not the pinned bytes")
    spec = importlib.util.spec_from_file_location(name, p)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


ag_show = _load("ag_show_for_aq", "stage-ag/tools/ag_show.py", "stage-ag/tools/ag_show.py")
ae_show = ag_show.ae_show
ae_show.LAYOUTS["stage-aq"] = (STAGE, "aq-g", "aq-m2c", "aq-c")
sys.path.insert(0, str(STAGE / "client" / "src"))               # the peer's civ (request-layer lexer) for the classifier
ap = _load("ap_server_for_aq", "stage-ap/tools/ap_server.py", "stage-ap/tools/ap_server.py")


def rj(p):
    try:
        return json.loads(Path(p).read_text())
    except (OSError, ValueError):
        return None


def cell_dir(c, d):
    return STAGE / "tools-global" / "roots" / f"{c}-{d}" / "client" / "cells" / f"aq-g-{c}-{d}"


def rounds(c, d, g):
    """Per round: proposed / eligible / certified ids, and the PC-low-bit forms of each proposed candidate."""
    out = []
    gd = cell_dir(c, d)
    for b in ((g.get("ag") or {}).get("batches") or []):
        n = b["batch"]
        pre = TURN.get(n, f"h{n}")
        req, resp = rj(gd / f"{pre}-request.json"), rj(gd / f"{pre}-response.json")
        rows = {r["path"]: r for r in (((req or {}).get("context") or {}).get("vocabulary") or {}).get("allowed") or []}
        exprs = {x.get("id"): x.get("expression") for x in ((resp or {}).get("candidates") or [])}
        low = {cid: ap.low_bit_forms(e, rows) for cid, e in exprs.items() if e and rows}
        out.append({"round": n, "run": b.get("run"), "outcome": b.get("outcome"),
                    "max_candidates": (req or {}).get("max_candidates"),
                    "proposed": list(b.get("candidates") or []), "eligible": list(b.get("eligible") or []),
                    "certified": list(b.get("certified") or []),
                    "pc_low_proposed": {k: v for k, v in low.items() if v},
                    "pc_low_certified": {k: low[k] for k in (b.get("certified") or []) if low.get(k)},
                    "end_t": b.get("end_t"), "retry": (b.get("retry") or {}).get("targets")})
    return out


def row(c, d, host, coll):
    r = ae_show.cell_row(c, d, host, "stage-aq", coll)
    g = rj(cell_dir(c, d) / "cell.json") or {}
    a = (g.get("ag") or {})
    r["driver"] = g.get("driver") or "table default"
    r["stage_aq"] = {k: (g.get("stage_aq") or {}).get(k) for k in ("anomaly_listing", "candidate_cap", "lc_MAX_H")}
    r["ag"] = a.get("summary") or {}
    r["rounds"] = rounds(c, d, g) if g else []
    cert = [(x["round"], k, v) for x in r["rounds"] for k, v in x["pc_low_certified"].items()]
    r["pc_low_certified"] = cert
    r["pc_low_proposed_n"] = sum(len(x["pc_low_proposed"]) for x in r["rounds"])
    if "finals" in r:
        r["whole"] = bool(r["finals"]["BH"]["RD"]["credited"] and r["finals"]["BH"]["PC"]["credited"])
    return r


def main():
    args = sys.argv[1:]
    if args[:1] in (["-h"], ["--help"]):
        print(__doc__)
        return 0
    host = args[args.index("--ssh-host") + 1] if "--ssh-host" in args[:-1] else None
    plain = [a for a in args if not a.startswith("--") and a != host]
    bad = [a for a in plain if a not in ORDER]
    if bad:
        print(json.dumps({"refused": [f"unknown cell(s) {bad}; choose from {list(ORDER)}"]}))
        return 2
    targets = [(a.rsplit("-", 1)[0], int(a.rsplit("-", 1)[1])) for a in (plain or ORDER)]
    coll = ae_show.collector("stage-aq")
    rows = [row(c, d, host, coll) for c, d in targets]
    if "--json" in args:
        print(json.dumps(rows, indent=1, sort_keys=True, default=str))
        return 0
    if not host:
        print("note: no --ssh-host: BH final times are call ends ('~'), not determination stamps")
    t = ae_show.cell_text

    def cell(v):
        return "%s [%s]" % (t(v), v["source"] or "-") if v["credited"] else t(v)
    print("%-8s %-6s %-8s %-26s %-16s | %-24s %-24s %-5s | %s" % (
        "cell", "driver", "req/prod", "per round prop/elig/cert", "end", "BH RD [stage]", "BH PC [stage]", "whole",
        "PC-low-bit helper certified (round) / PC-low-bit proposed"))
    for x in rows:
        tag = f"{x['case']}-{x['draw']}"
        if not x["present"]["global"]:
            print("%-8s not started" % tag)
            continue
        a, fz = x["ag"], x["finals"]
        per = " ".join("%d:%d/%d/%d" % (y["round"], len(y["proposed"]), len(y["eligible"]), len(y["certified"]))
                       for y in x["rounds"]) or "-"
        end = (a.get("end") or {}).get("reason", "-") if isinstance(a.get("end"), dict) else "-"
        lowc = ", ".join("r%d %s" % (n, k) for n, k, _ in x["pc_low_certified"]) or "no"
        print("%-8s %-6s %-8s %-26s %-16s | %-24s %-24s %-5s | %s / %d" % (
            tag, "rd*" if "override" in x["driver"] else "table", "%s/%s" % (a.get("requested", "-"),
                                                                            a.get("productive", "-")),
            per, end[:16], cell(fz["BH"]["RD"]), cell(fz["BH"]["PC"]), "yes" if x["whole"] else "no",
            lowc, x["pc_low_proposed_n"]))
        if "--summary" not in args:
            for y in x["rounds"]:
                print("         r%d %-7s cap %s outcome %-24s certified %s%s" % (
                    y["round"], y["run"], y["max_candidates"], y["outcome"], y["certified"],
                    "" if not y["pc_low_certified"] else "  PC-low: %s" % y["pc_low_certified"]))
            print("         batch ends %s; end %s" % (a.get("end_t_per_batch"), a.get("end")))
    print("rd* = jalr driven by RD (Stage AK override; table default pc)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
