#!/usr/bin/env python3
"""Read-only reader and collector for Stage W M1R cells (zero Jasper, zero model). Reuses Stage I's ri_report.py and
ri_show.py UNCHANGED, re-pointed process-locally at the Stage W areas (as Stage O's ro_show.py does):
  ri_report.STAGE -> stage-w (reads stage-w/cells, stage-w/runs; writes stage-w/reports/<cell>.json, exclusive)
  ri_report.AREA  -> $FP/artifacts/boundary-rfram-20261201/stage-w (server cell, finals, staged lfi_attrib.py)
Per cell it prints ri_show's block (unless --brief) and a BATCHES block: every helper batch taken (round, SST binding,
outcome), candidates proposed (the model's response for that round's helper turn, read from the local turn record)
/ not admitted / gate not blocking (both "gated out") / certified (proved_local); the learning end offset and
reason; the final dispatch offset; the credit time per original and whether the whole case is credited.

  python3 -B rw_show.py rw-m1r-sw-1 [...]            (an existing stage-w/reports/<cell>.json is reused)
  python3 -B rw_show.py --brief rw-m1r-sw-1 [...]    (BATCHES only)
  python3 -B rw_show.py --collect                    (BATCHES of every stage-w cell, then a one-line table)
  python3 -B rw_show.py --stock                      (the same table for the stock-rule M1R draws on record, from the
                                                      cached Stage I/O reports and their local turn records)"""
import json
from pathlib import Path
import sys

TOOLS = Path(__file__).resolve().parent
STAGE = TOOLS.parent
L = STAGE.parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(L / "stage-i" / "tools"))
import ri_report  # noqa: E402
import ri_show  # noqa: E402

ri_report.STAGE = STAGE
ri_report.AREA = f"{ri_report.WS}/artifacts/boundary-rfram-20261201/stage-w"
_report = ri_report.report
STOCK = {"stage-i": "ri-m1r-", "stage-o": "ro-m1r-"}


def cached_report(cell, stage=STAGE):
    path = stage / "reports" / f"{cell}.json"
    if path.is_file():
        return json.loads(path.read_text())
    if stage != STAGE:
        return None
    return _report(cell)


ri_report.report = cached_report


def proposed(stage, cell):
    """{round: [candidate ids]} from the local helper turn records (the model's normalized response)."""
    out = {}
    for path in sorted((stage / "runs" / cell / "case" / "turns").glob("helper-*/provider/normalized-response.json")):
        r = int(path.parents[1].name.split("-")[1])
        try:
            out[r] = [c.get("id") for c in json.loads(path.read_text()).get("candidates") or []]
        except ValueError:
            out[r] = None
    return out


def batches(cell, stage=STAGE):
    r = cached_report(cell, stage)
    if r is None:
        return {"cell": cell, "error": "no cached report"}
    asked = proposed(stage, cell)
    rows = []
    for rd in (r.get("server") or {}).get("rounds", []):
        h = rd.get("helper")
        if not h:
            continue
        cands, proofs = h.get("candidates") or {}, h.get("proofs") or {}
        ids = asked.get(rd["round"])
        n_prop = len(ids) if ids is not None else None
        eligible = [c for c, v in cands.items() if v.get("eligible")]
        rows.append({"round": rd["round"], "binding": h.get("residual"), "target": h.get("target"),
                     "outcome": h.get("outcome"), "proposed": n_prop,
                     "not_admitted": None if n_prop is None else n_prop - len(cands),
                     "gate_not_blocking": len(cands) - len(eligible),
                     "certified": sum(1 for v in proofs.values() if v.get("verdict") == "proved_local"),
                     "proof_verdicts": {c: v.get("verdict") for c, v in proofs.items()}})
    learning, fin, credit = r.get("learning") or {}, r.get("final") or {}, r.get("credit") or {}
    return {"cell": cell, "helper_batches": len(rows), "batches": rows,
            "learning_end_offset": learning.get("end_offset"),
            "learning_end_reason": learning.get("loop_outcome") or learning.get("unattended_outcome"),
            "learning_cutoff": learning.get("cutoff"),
            "final_dispatch_offset": fin.get("dispatch_offset"), "final_limit_seconds": fin.get("limit_seconds"),
            "credit": {t: (round(credit[t]["offset_seconds"], 1) if (credit.get(t) or {}).get("credited")
                           else (credit.get(t) or {}).get("label")) for t in ("rd", "pc")},
            "whole_case": bool(credit.get("full_case_credited"))}


def line(b):
    if "error" in b:
        return f"{b['cell']:16s} {b['error']}"
    per = " ".join(f"[{x['proposed']}/{(x['not_admitted'] or 0) + x['gate_not_blocking']}/{x['certified']}"
                   f"{'' if x['outcome'] == 'local_helpers_proved' else ' ' + str(x['outcome'])}]" for x in b["batches"])
    end = b["learning_end_offset"]
    disp = b["final_dispatch_offset"]
    return (f"{b['cell']:16s} batches={b['helper_batches']} {per} | learn_end="
            f"{None if end is None else round(end, 1)} {b['learning_end_reason']} | final_dispatch="
            f"{None if disp is None else round(disp, 1)} | RD={b['credit']['rd']} PC={b['credit']['pc']} "
            f"whole={b['whole_case']}")


def main(argv):
    brief = "--brief" in argv
    if "--stock" in argv:
        print("cell             batches [proposed/gated out/certified] | learning end | final dispatch | credit")
        for name, prefix in STOCK.items():
            stage = L / name
            for path in sorted((stage / "reports").glob(prefix + "*.json")):
                print(line(batches(path.stem, stage)))
        return 0
    cells = [c for c in argv if not c.startswith("--")]
    if "--collect" in argv:
        cells = sorted(p.name for p in (STAGE / "cells").glob("rw-*") if (p / "fresh.json").is_file())
    rows = []
    for c in cells:
        if not brief and "--collect" not in argv:
            ri_show.show(c)
        b = batches(c)
        rows.append(b)
        print(" BATCHES " + json.dumps(b, indent=1, default=str))
    if "--collect" in argv:
        print("cell             batches [proposed/gated out/certified] | learning end | final dispatch | credit")
        for b in rows:
            print(line(b))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
