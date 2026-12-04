#!/usr/bin/env python3
"""Server-side, read-only round extractor for one Stage V cell (zero Jasper, zero model). Sent over ssh by rv_show.py:
  ssh eda-N python3 -B - CELL_DIR < rv_rounds.py
Prints JSON: per loop round, the consumer verdicts, each abstract counterexample's class (first divergence of the free
cpu-facing rf_ram_if outputs against Stage R's model, stage-r/tools/rana.py replay(), imported unchanged), the replay
verdicts, proposed / admitted contracts, gate verdicts, provider verdicts, retry targets, helper batches; then the
first consumer with no abstract counterexample. Nothing is written."""
import json
import os
from pathlib import Path
import sys

try:
    WS = os.environ.get("CIV_SITE_ROOT") or open(os.path.expanduser("~/.civ_site_root")).read().strip()
except OSError:
    WS = ""
if not WS.startswith("/"):
    raise SystemExit("set CIV_SITE_ROOT (or ~/.civ_site_root) to the absolute project root on the hosts")
# Stage Q's q2 (imported by rana) reads FP/OUT/NOTES from the environment at import; it only builds paths from them.
for _k, _v in (("FP", WS), ("OUT", "/nonexistent-rv-rounds"), ("NOTES", "/nonexistent-rv-rounds")):
    os.environ.setdefault(_k, _v)
sys.path.insert(0, f"{WS}/research-notes/workspace/boundary-rfram-2026-12-01/stage-r/tools")
try:
    import rana  # noqa: E402  (imports Stage Q's q2.cycles by absolute path)
except Exception as exc:                                         # classification is optional
    rana, RANA_ERROR = None, repr(exc)
else:
    RANA_ERROR = None


def load(path):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError, TypeError):
        return None


def classify(run_dir, waveform):
    if rana is None:
        return {"class": "unclassified", "why": RANA_ERROR}
    try:
        rows = [r for _, r in rana.cycles(Path(run_dir) / waveform)]
        if not any(k.startswith(rana.P) for k in rows[0]):
            return {"class": "unclassified", "why": "no rf_ram_if port in the VCD", "frames": len(rows)}
        seq = rana.replay(rows)
    except Exception as exc:
        return {"class": "unclassified", "why": repr(exc)[:300]}
    divs = [(s["cycle"], dv) for s in seq for dv in s["divergences"]]
    laws = {}
    for c, dv in divs:
        laws.setdefault(dv["law"], []).append(c)
    first = divs[0] if divs else None
    # Stage R's "first used" divergence needs cpu.cnt_en, which the stock consumer VCD does not export (it adds only
    # the cut instance's ports); then it is None and `law_order` (laws by first cycle) is the reading aid.
    have_cnt = any(s["cnt_en"] is not None for s in seq)
    used = next(((c, dv) for c, dv in divs if seq[c]["cnt_en"] == 1 or dv["port"] == "o_ready"), None) \
        if have_cnt else None
    return {"class": first[1]["law"] if first else "no_divergence", "first_cycle": first[0] if first else None,
            "first": first[1] if first else None, "frames": len(rows),
            "first_used": used, "cnt_en_exported": have_cnt,
            "law_order": sorted(laws, key=lambda k: laws[k][0]),
            "laws": {k: v[:8] for k, v in laws.items()}}


def consumer_view(phase):
    rec = load(Path(phase) / "record.json") or {}
    run_dir = (rec.get("call") or {}).get("run_dir")
    out = {"phase": Path(phase).name, "run_id": rec.get("run_id"), "cut_valid": rec.get("cut_valid"),
           "assumed_contracts": [c.get("name") for c in rec.get("contracts") or []], "targets": {}}
    for t, v in (rec.get("targets") or {}).items():
        nat = v.get("native") or {}
        row = {"verdict": v.get("verdict"), "status": nat.get("status"), "trace_length": nat.get("trace_length")}
        if v.get("verdict") == "abstract_cex_unresolved" and (v.get("trace") or {}).get("waveform") and run_dir:
            row["cex"] = classify(run_dir, v["trace"]["waveform"])
        out["targets"][t] = row
    out["abstract_cex"] = sorted(t for t, r in out["targets"].items() if r["verdict"] == "abstract_cex_unresolved")
    return out


def contracts_of(entry):
    resp = entry.get("response") or {}
    proposed = []
    norm = load(resp.get("response")) if resp.get("response") else None
    for c in (norm or {}).get("candidates", []) if isinstance(norm, dict) else []:
        proposed.append({k: c.get(k) for k in ("id", "expression")})
    admitted = load(resp.get("contracts")) if resp.get("contracts") else None
    adm = [{k: c.get(k) for k in ("name", "shape", "expression")} for c in (admitted or {}).get("contracts", [])]
    not_imported = (admitted or {}).get("not_imported")
    prov = load(Path(entry["provider"]) / "record.json") if entry.get("provider") else None
    pv = {c.get("name"): {"verdict": c.get("verdict"), "shape": c.get("shape"),
                          "time": (c.get("event") or {}).get("time")} for c in (prov or {}).get("contracts", [])}
    return {"status": resp.get("status"), "proposed": proposed, "admitted": adm, "not_imported": not_imported,
            "gate": (entry.get("gate") or {}).get("verdicts"), "gate_baseline": (entry.get("gate") or {}).get("baseline"),
            "provider": pv, "provider_usable": (prov or {}).get("usable"),
            "provider_scope_note": ((prov or {}).get("evidence") or {}).get("context", {}).get("scope")
            if isinstance(((prov or {}).get("evidence") or {}).get("context"), dict) else None}


def main(cell_dir):
    cell = Path(cell_dir)
    loop = load(cell / "loop" / "loop.json")
    if loop is None:
        return {"cell": cell.name, "error": "no loop/loop.json"}
    rounds, free_at = [], None
    for k, entry in enumerate(loop.get("rounds", []), 1):
        row = {"round": k, "kind": "C" if "request" in entry else ("H" if "helper" in entry else "consumer_only"),
               "outcome": entry.get("outcome")}
        if entry.get("consumer"):
            row["consumer"] = consumer_view(entry["consumer"])
            if not row["consumer"]["abstract_cex"] and free_at is None:
                free_at = {"round": k, "consumer": row["consumer"]["phase"]}
        row["replays"] = {t: (load(Path(p) / "record.json") or {}).get("verdict")
                          for t, p in (entry.get("replays") or {}).items()}
        if "request" in entry:
            row["request"] = {"driver": entry["request"].get("driver"), "sha256": entry["request"].get("sha256")}
            row.update(contracts_of(entry))
            prog = entry.get("progress") or {}
            row["progress"] = {k2: prog.get(k2) for k2 in ("by", "old_witness_excluded", "retry_targets",
                                                          "transfer_closed", "target")}
        if "helper" in entry:
            hb = entry["helper"]
            row["helper"] = {"target": hb.get("target"), "outcome": hb.get("outcome"),
                             "residual": hb.get("residual"),
                             "eligible": (hb.get("gate_summary") or {}).get("eligible"),
                             "proofs": {cid: (load(Path(p) / "record.json") or {}).get("verdict")
                                        for cid, p in (hb.get("proofs") or {}).items()}}
        rounds.append(row)
    last = rounds[-1] if rounds else {}
    tail = (last.get("progress") or {}).get("retry_targets")
    if free_at is None and tail and not any(v == "abstract_cex_unresolved" for v in tail.values()):
        free_at = {"round": len(rounds), "consumer": "retry of the last round (progress.retry_targets)"}
    return {"cell": cell.name, "boundary": loop.get("boundary"), "policy": loop.get("policy"), "m1": loop.get("m1"),
            "c_rounds_used": sum(1 for r in rounds if r["kind"] == "C"), "rounds": rounds,
            "no_abstract_cex_from": free_at, "rana": RANA_ERROR or "ok"}


if __name__ == "__main__":
    print(json.dumps([main(d) for d in sys.argv[1:]], indent=1, default=str))
