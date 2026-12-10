#!/usr/bin/env python3
"""LLM cost of the stored BC / M1 cells of Table 1 (zero model, local records only).

  python3 -B tools/llm_cost.py [--stage4]     # --stage4: the new a8-* cells instead of the old ones

Per cell: the provider's own `total_cost_usd` (list price, as the CLI reports it) is cumulative within one session, so
the cell cost is the sum over its sessions of the largest value seen in that session's turns
(runs/<cell>/case/turns/*/provider/stdout.json). Also: model turns, provider seconds (duration_ms), tokens.
Writes preflight/llm-cost.json (or preflight/llm-cost-stage4.json) and prints per-arm totals.
"""
import json
from pathlib import Path
import statistics
import sys

TOOLS = Path(__file__).resolve().parent
STAGE = TOOLS.parent
L = STAGE.parent.parent / "boundary-rfram-2026-12-01"
OLD = [("stage-i", "ri"), ("stage-o", "ro"), ("stage-u", "ru"), ("stage-ai", "rai")]


def cell_cost(runs_dir):
    sessions, turns, secs, tok = {}, 0, 0.0, {"input": 0, "output": 0, "cache_read": 0, "cache_creation": 0}
    for p in sorted((runs_dir / "case" / "turns").glob("*/provider/stdout.json")):
        try:
            d = json.loads(p.read_text())
        except (OSError, ValueError):
            continue
        turns += 1
        sid = d.get("session_id") or p.parent.parent.name
        sessions[sid] = max(sessions.get(sid, 0.0), float(d.get("total_cost_usd") or 0.0))
        secs += (d.get("duration_ms") or 0) / 1000.0
        u = d.get("usage") or {}
        tok["input"] += u.get("input_tokens") or 0
        tok["output"] += u.get("output_tokens") or 0
        tok["cache_read"] += u.get("cache_read_input_tokens") or 0
        tok["cache_creation"] += u.get("cache_creation_input_tokens") or 0
    return {"usd": round(sum(sessions.values()), 4), "sessions": len(sessions), "turns": turns,
            "provider_seconds": round(secs, 1), "tokens_last_turn_usage_sum": tok}


def main():
    new = "--stage4" in sys.argv
    roots = [(STAGE, "a8")] if new else [(L / s, p) for s, p in OLD]
    rows = {}
    for root, prefix in roots:
        for d in sorted((root / "runs").glob(f"{prefix}-*")):
            if (d / "case").is_dir() and d.name.split("-")[1] in ("bc", "m1r"):
                rows[d.name] = cell_cost(d)
    out = {"cells": rows, "per_arm": {}}
    for arm in ("bc", "m1r"):
        v = [r["usd"] for k, r in rows.items() if k.split("-")[1] == arm]
        if v:
            out["per_arm"][arm] = {"cells": len(v), "usd_total": round(sum(v), 2), "usd_mean": round(sum(v) / len(v), 2),
                                   "usd_median": round(statistics.median(v), 2), "usd_min": round(min(v), 2),
                                   "usd_max": round(max(v), 2)}
    (STAGE / "preflight").mkdir(exist_ok=True)
    (STAGE / "preflight" / ("llm-cost-stage4.json" if new else "llm-cost.json")).write_text(json.dumps(out, indent=1))
    print(json.dumps(out["per_arm"], indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
