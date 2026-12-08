"""Summarize BH runs, one row per run x case. Usage: python3 flows/summarize.py runs/*/results.jsonl"""
import json
import sys
from collections import defaultdict


def main(paths):
    rows = defaultdict(list)
    for path in paths:
        for line in open(path):
            record = json.loads(line)
            run = record["model"].split("/")[-1]
            if record.get("helper_mode", "independent") != "independent":
                run += "+" + record["helper_mode"]
            if record.get("replay_from"):
                run += " (replay)"
            rows[(run, record["case"])].append(record)
    print(f"{'run':40s} {'case':32s} {'proven':>8s} {'mean wall s':>12s} {'cost $':>9s}  verdicts")
    for (run, case), records in sorted(rows.items()):
        proven = sum(r["verdict"] == "proven" for r in records)
        wall = sum(r["wall_seconds"] or 0 for r in records) / len(records)
        costs = [r["cost_usd"] for r in records if r["cost_usd"] is not None]
        cost = f"{sum(costs):.4f}" if costs else "-"
        verdicts = " ".join(str(r["verdict"]) + ("!" if r["error"] else "") for r in sorted(records, key=lambda r: r["draw"]))
        print(f"{run:40s} {case:32s} {proven:>3d}/{len(records):<4d} {wall:12.0f} {cost:>9s}  {verdicts}")
    print("\n'!' marks a job that hit a driver error (see its record.json).")


if __name__ == "__main__":
    main(sys.argv[1:])
