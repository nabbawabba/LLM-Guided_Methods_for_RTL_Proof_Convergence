#!/usr/bin/env python3
"""Read-only per-cell extraction of a stage-c server cell (zero Jasper): contracts (certified / rejected with reason),
local helpers with verdicts, rounds and native calls. Run on the server:  python3 -B rc_extract.py <cell_dir>
Self-declared records are read as written; the native audit is lfw_attrib.py / the final tool, not this script."""
import json
from pathlib import Path
import sys


def load(p):
    try:
        return json.loads(Path(p).read_text())
    except (OSError, ValueError):
        return None


def main(cell):
    cell = Path(cell)
    loop = load(cell / "loop" / "loop.json") or {}
    out = {"cell": cell.name, "driving_property": loop.get("driving_property"), "policy": loop.get("policy"),
           "m1": loop.get("m1"), "rounds": [], "phases": sorted(p.name for p in (cell / "job" / "phases").glob("*"))}
    for k, r in enumerate(loop.get("rounds") or [], 1):
        row = {"round": k, "outcome": r.get("outcome"),
               "consumer_targets": ((load(Path(r["consumer"]) / "record.json") or {}).get("targets") and
                                    {t: v.get("verdict") for t, v in
                                     load(Path(r["consumer"]) / "record.json")["targets"].items()}) if r.get("consumer") else None,
               "replays": {t: (load(Path(p) / "record.json") or {}).get("verdict") for t, p in (r.get("replays") or {}).items()}}
        resp = r.get("response") or {}
        if resp.get("contracts"):
            cf = load(resp["contracts"]) or {}
            gate = (r.get("gate") or {}).get("verdicts") or {}
            prov = {}
            if r.get("provider"):
                for c in (load(Path(r["provider"]) / "record.json") or {}).get("contracts") or []:
                    prov[c.get("name")] = c.get("verdict")
            row["contract_response"] = {"status": cf.get("status") or resp.get("status"), "origin": resp.get("origin")}
            row["contracts"] = [{"name": c["name"], "shape": c.get("shape"), "expression": c["expression"],
                                 "gate": gate.get(c["name"]), "provider": prov.get(c["name"])}
                                for c in cf.get("contracts") or []]
            row["not_admitted"] = [{"expression": c.get("expression"), "verdict": c.get("verdict"), "reason": c.get("reason")}
                                   for c in cf.get("not_imported") or []]
            row["gate_baseline"] = (r.get("gate") or {}).get("baseline")
            row["progress"] = r.get("progress")
        h = r.get("helper")
        if h:
            hg = load(Path(h["gate"]) / "record.json") if h.get("gate") else None
            row["helper"] = {"outcome": h.get("outcome"), "residual": h.get("residual"), "target": h.get("target"),
                             "sst": h.get("sst"), "gate_baseline": (h.get("gate_summary") or {}).get("baseline"),
                             "candidates": {cid: {"expression": v.get("expression"), "gate": v.get("gate_verdict"),
                                                  "eligible": v.get("eligible"), "feedback": v.get("feedback")}
                                            for cid, v in ((hg or {}).get("candidates") or {}).items()},
                             "proofs": {cid: {k: (load(Path(p) / "record.json") or {}).get(k)
                                              for k in ("expression", "verdict", "native_problem")}
                                        for cid, p in (h.get("proofs") or {}).items()},
                             "admission": {k: v for k, v in h.items() if k in ("admission", "not_admitted", "rejected")}}
        out["rounds"].append(row)
    print(json.dumps(out, indent=1, default=str))


if __name__ == "__main__":
    main(sys.argv[1])
