#!/usr/bin/env python3
"""Read-only reader for finished Stage O cells (zero Jasper, zero model). Reuses Stage I's ri_report.py, ri_show.py
and the server copy of ri_stamps.py UNCHANGED, re-pointed process-locally at the Stage O areas:
  ri_report.STAGE -> stage-o (reads stage-o/cells, stage-o/runs; writes stage-o/reports/<cell>.json, exclusive)
  ri_report.AREA  -> $FP/artifacts/boundary-rfram-20261201/stage-o (server cell, finals, staged lfi_attrib.py)
Then prints ri_show's compact block plus a FACTS block: per-target credit seconds on the case clock, the
certified contracts and certified local helpers (the sets the cut final assumed, with their text; if no final ran,
the ones certified during learning), and a validity line.
  python3 -B ro_show.py ro-bc-add-1 [...]          (an existing stage-o/reports/<cell>.json is reused, not rewritten)
  python3 -B ro_show.py --json ro-bc-add-1 [...]   (FACTS only, as JSON)"""
import json
from pathlib import Path
import re
import sys

TOOLS = Path(__file__).resolve().parent
STAGE = TOOLS.parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(STAGE.parent / "stage-i" / "tools"))
import ri_report  # noqa: E402
import ri_show  # noqa: E402

ri_report.STAGE = STAGE
ri_report.AREA = f"{ri_report.WS}/artifacts/boundary-rfram-20261201/stage-o"
_report = ri_report.report


def cached_report(cell):
    path = STAGE / "reports" / f"{cell}.json"
    return json.loads(path.read_text()) if path.is_file() else _report(cell)


ri_report.report = cached_report


def facts(cell):
    r = cached_report(cell)
    rec = json.loads((STAGE / "cells" / cell / "fresh.json").read_text())
    contracts, helpers = {}, {}
    for rd in (r.get("server") or {}).get("rounds", []):
        for c in rd.get("contracts", []):
            contracts[c["name"]] = c
        h = rd.get("helper") or {}
        for cid, v in (h.get("proofs") or {}).items():
            helpers[cid] = v
    f = r["final"]
    assumed = f.get("assumed") or {}
    if f.get("launched") and assumed:
        source = "assumed by the cut final"
        cn = [re.sub(r"^civ_hc_", "", n) for n in assumed.get("contracts", [])]
        hn = [re.sub(r"^civ_lh\d*_", "", n) for n in assumed.get("local_helpers", [])]
    else:
        source = "certified during learning (no final assumption list)"
        cn = sorted({n for rd in r["server"].get("rounds", []) if rd.get("outcome") == "certified"
                     for n in (rd.get("progress") or {}).get("by", [])})
        hn = sorted(k for k, v in helpers.items() if v.get("verdict") == "proved_local")
    credit = r.get("credit") or {}
    jobs = sorted({c["engine_jobs"] for c in r["native_calls_learning"]}, key=str)
    cut_jobs = (f.get("cut_call") or {}).get("engine_jobs")
    valid = {"outcome_completed": r.get("outcome") == "completed", "lane_released": r.get("lane_released"),
             "final_status": f.get("status"), "final_refusal": f.get("refusal"), "final_problems": f.get("problems"),
             "learning_engine_jobs": jobs, "final_engine_jobs": cut_jobs,
             "attribution_attributed": r["attribution"].get("attributed"),
             "attribution_problems": r["attribution"].get("problems"),
             "pin": (rec.get("stage_i") or {}).get("pin", {}).get("commit", "")[:7],
             "wrapper": (rec.get("stage_o") or {}).get("wrapper_sha256", "")[:8],
             "ri_local": (rec.get("stage_o") or {}).get("ri_local_sha256", "")[:8]}
    valid["technically_valid"] = bool(valid["outcome_completed"] and valid["lane_released"]
                                      and valid["attribution_attributed"] and jobs == [8]
                                      and (not f.get("launched") or (f.get("status") == "completed"
                                                                     and cut_jobs in (8, None))))
    return {"cell": cell,
            "credit_seconds": {t: (round(credit[t]["offset_seconds"], 1) if (credit.get(t) or {}).get("credited")
                                   else None) for t in ("rd", "pc")},
            "credit_stage": {t: (credit.get(t) or {}).get("stage") if (credit.get(t) or {}).get("credited")
                             else (credit.get(t) or {}).get("label") for t in ("rd", "pc")},
            "whole_case": bool(credit.get("full_case_credited")),
            "facts_source": source,
            "contracts": {"count": len(cn), "items": [{"name": n, **{k: (contracts.get(n) or {}).get(k) for k in
                                                                   ("shape", "expression", "provider")}} for n in cn]},
            "local_helpers": {"count": len(hn), "items": [{"name": n, "expression": (helpers.get(n) or {}).get(
                "expression"), "verdict": (helpers.get(n) or {}).get("verdict")} for n in hn]},
            "validity": valid}


if __name__ == "__main__":
    as_json = "--json" in sys.argv[1:]
    cells = [c for c in sys.argv[1:] if c != "--json"]
    if as_json:
        print(json.dumps([facts(c) for c in cells], indent=1, default=str))
    else:
        for c in cells:
            ri_show.show(c)
            print(" FACTS " + json.dumps(facts(c), indent=1, default=str))
