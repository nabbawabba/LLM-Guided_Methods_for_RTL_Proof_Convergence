#!/usr/bin/env python3
"""Read-only re-derivation of cut-final determination stamps (zero Jasper): for one Stage I final directory,
read result.json (tool_start_epoch_ms) and the cut run's events.jsonl, and match each -on_determined callback to
its target with the property name unescaped (the 3bccd14 rule). Also reads console.log session brackets.
  python3 -B ri_stamps.py <final dir>"""
import html
import json
from pathlib import Path
import re
import sys

TARGETS = {"rd": "testbench.checker_inst.o_rd_wdata_match", "pc": "testbench.checker_inst.o_pc_wdata_match"}
STAMP = re.compile(r"Exited with Success \(@ ([\d.]+) s\)")
IPF = re.compile(r'^INFO \(IPF057\): \d+\.\d+\.(\S+): The property "([^"]+)" was proven in ([\d.]+) s\.')


def plain(name):
    return html.unescape(str(name)).removeprefix("<embedded>::")


def main(final_dir):
    final_dir = Path(final_dir)
    report = json.loads((final_dir / "result.json").read_text())
    call = json.loads((final_dir / "cut" / "call.json").read_text())
    run = Path(call["run_dir"])
    events = [json.loads(l) for l in (run / "events.jsonl").read_text().splitlines() if l.strip()]
    marks = {e["mark"]: int(e["epoch_ms"]) for e in events if e.get("event") == "cf_mark"}
    t0 = report["tool_start_epoch_ms"]
    out = {"final_dir": str(final_dir), "run_id": call["run_id"], "tool_start_epoch_ms": t0, "marks": marks,
           "prove_start_from_tool_start": (marks["prove_start"] - t0) / 1000 if "prove_start" in marks else None,
           "targets": {}}
    lines = (run / "console.log").read_text(errors="replace").splitlines() if (run / "console.log").is_file() else []
    stamps = [(i, float(m.group(1))) for i, l in enumerate(lines) for m in [STAMP.search(l)] if m and float(m.group(1)) > 0]
    for t, prop in TARGETS.items():
        final = next((e for e in events if e.get("event") == "property" and plain(e.get("property")) == prop), {})
        cb = next((e for e in events if e.get("event") == "cf_determined" and plain(e.get("property")) == prop), None)
        row = {"final_status": final.get("status"), "engine": final.get("engine"), "engine_local_seconds": final.get("time"),
               "callback": None if cb is None else {"status": cb.get("status"), "epoch_ms": cb.get("epoch_ms"),
                                                    "engine": cb.get("engine")}}
        if cb is not None and cb.get("status") in (None, final.get("status")):
            at = int(cb["epoch_ms"])
            row.update(seconds_from_prove_start=(at - marks["prove_start"]) / 1000,
                       seconds_from_tool_start=(at - t0) / 1000)
        brackets = []
        for i, l in enumerate(lines):
            m = IPF.match(l)
            if m and plain(m.group(2)) == prop:
                before = [s for j, s in stamps if j < i]
                after = [s for j, s in stamps if j > i]
                brackets.append({"engine": m.group(1), "engine_local_seconds": float(m.group(3)),
                                 "session_lower_s": max(before) if before else 0.0,
                                 "session_upper_s": min(after) if after else None})
        row["session_brackets"] = brackets
        out["targets"][t] = row
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main(sys.argv[1])
