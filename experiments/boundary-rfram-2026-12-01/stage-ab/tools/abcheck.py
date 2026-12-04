#!/usr/bin/env python3
"""Stage AB validity check and summary. abcheck.py DIR [DIR ...] -> prints; writes DIR/ab-summary.json.
Times: elapsed seconds from the cf_mark prove_start to each cf_determined stamp (Stage R rk.py method)."""
import json, re, sys
from pathlib import Path
for d in map(Path, sys.argv[1:]):
    r = json.loads((d / "run.json").read_text()); m = json.loads((d / "run.meta.json").read_text())
    p = json.loads((d / "plan.json").read_text()); ev = r.get("events", [])
    start = next((int(e["epoch_ms"]) for e in ev if e.get("event") == "cf_mark" and e.get("mark") == "prove_start"), None)
    det = {e["property"].split(".")[-1]: {"status": e.get("status"), "elapsed": (int(e["epoch_ms"]) - start) / 1000,
                                         "engine": e.get("engine"), "trace_length": e.get("trace_length")}
           for e in ev if e.get("event") == "cf_determined" and start is not None}
    final = {e["property"].split(".")[-1]: e.get("status") for e in ev if e.get("event") == "property"}
    assumes = [e.get("assumes") for e in ev if e.get("event") == "h_assumes"]
    names = sorted({a.split("::")[-1].split(".")[-1] for a in (assumes[-1].split() if assumes else [])})
    pol = [e for e in ev if e.get("event") == "proof_policy"]
    want = sorted(["civ_hc_" + n if not n.startswith("civ_hc_") else n for n in p["learned"]])
    hc = sorted(n for n in names if n.startswith("civ_hc_"))
    eh = sorted(n for n in names if n.startswith("e1_h_"))
    checks = {"outcome_completed": r.get("outcome") == "completed", "jobs_8": m.get("engine_jobs") == 8,
              "head": m.get("worktree_head", "").startswith("1b2a138"), "learned_roster": hc == want,
              "helpers_as_r4": eh == sorted(re.findall(r"^assume -name (e1_h_\w+) ", Path(p["source_script"]).read_text(), re.M)), "no_reference": not any(n.startswith("r_C") for n in names),
              "limit_1800": bool(pol) and "1800" in str(pol[0].get("prove_time_limit")),
              "prove_start": start is not None}
    s = {"case": p["case"], "run_id": r.get("run_id"), "outcome": r.get("outcome"), "meta": m, "checks": checks,
         "valid": all(checks.values()), "determined": det, "final": final, "proof_policy": pol,
         "assume_roster": names, "runner_elapsed": r.get("elapsed_seconds")}
    (d / "ab-summary.json").write_text(json.dumps(s, indent=1) + "\n")
    print(d.name, "valid" if s["valid"] else f"INVALID {checks}", m["host"], m["load1_at_launch"],
          m["gate_entries_at_launch"], m["utc_start"], m["utc_end"], round(m["outer_wall_seconds"], 1),
          {k: (v["status"], v["elapsed"], v["trace_length"]) for k, v in det.items()}, final, pol[:1])
