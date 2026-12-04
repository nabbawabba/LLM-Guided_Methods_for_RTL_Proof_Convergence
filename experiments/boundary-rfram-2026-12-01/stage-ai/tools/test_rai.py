#!/usr/bin/env python3
"""Stage AI zero-model check of rai_local.py against the stored renders of the earlier draws.
Reads stage-u/preflight/ru-plan-check.json (Stage U / Z wrapper, nine cases) and stage-o/preflight/plan-check.json
(Stage O wrapper, six cases), renders rai_local's plan-check in a child process, and compares every rendered field
(start, init, coordinator argv, turn cap, model, clock, pin, peer, tool, runs, server cell) after replacing only
the cell id prefix/draw and the stage area. Writes stage-ai/preflight/test_rai.json; prints ALL OK or the diffs.
Also checks the id guards (draws 3 and 4 only; 4 refused without a draw-3 attempt and a registration file).
  python3 -B stage-ai/tools/test_rai.py"""
import json
from pathlib import Path
import re
import subprocess
import sys

TOOLS = Path(__file__).resolve().parent
STAGE = TOOLS.parent
L = STAGE.parent


def norm(cell_render, prefix, draw, stage_dir):
    s = json.dumps({k: v for k, v in cell_render.items() if k != "checks"}, sort_keys=True)
    s = re.sub(rf"\b{prefix}-(bc|m1r)-([a-z]+)-{draw}\b", r"<ID:\1-\2>", s)
    s = s.replace(f"boundary-rfram-20261201/{stage_dir}/", "boundary-rfram-20261201/<STAGE>/")
    s = s.replace(f"boundary-rfram-2026-12-01/{stage_dir}/", "boundary-rfram-2026-12-01/<STAGE>/")
    d = json.loads(s)
    if d.get("unattended_argv"):
        d["unattended_argv"][0] = "<python>"     # the local interpreter path, not a setting
    return d


def main():
    out = subprocess.run([sys.executable, "-B", str(TOOLS / "rai_local.py"), "plan-check"], capture_output=True,
                         text=True, cwd=L)
    rai = json.loads(out.stdout)
    refs = {"stage-u (ru, Stage U/Z)": (json.loads((L / "stage-u/preflight/ru-plan-check.json").read_text()), "ru", 1,
                                        "stage-u"),
            "stage-o (ro, Stage O)": (json.loads((L / "stage-o/preflight/plan-check.json").read_text()), "ro", 1,
                                      "stage-o")}
    res = {"rai_plan_check_ok": rai["ok"], "rai_problems": rai["problems"], "compare": {}, "guards": {}}
    ok = rai["ok"]
    for name, (ref, prefix, draw, sd) in refs.items():
        for cell, r in ref["cells"].items():
            _, lab, case, _ = cell.split("-")
            mine = rai["cells"].get(f"rai-{lab}-{case}-3")
            if mine is None:
                res["compare"][f"{name}:{cell}"] = "missing in rai"
                ok = False
                continue
            a, b = norm(r, prefix, draw, sd), norm(mine, "rai", 3, "stage-ai")
            diff = sorted(k for k in set(a) | set(b) if a.get(k) != b.get(k))
            res["compare"][f"{name}:{cell}"] = "identical" if not diff else {k: [a.get(k), b.get(k)] for k in diff}
            ok = ok and not diff
    sys.path.insert(0, str(TOOLS))
    import rai_local
    rai_local.bind_stage_ai()
    g = res["guards"]
    for d in (1, 2, 5):
        try:
            rai_local.cell_id("BC", "add", 8, d)
            g[f"draw_{d}_refused"] = False
        except SystemExit:
            g[f"draw_{d}_refused"] = True
    g["draw_3_id"] = rai_local.cell_id("M1R", "slt", 8, 3)
    g["draw_4_without_attempt"] = rai_local.run("BC", "bge", "eda-x", 4)   # refused before anything (no cell, no log)
    ok = ok and all(v for k, v in g.items() if k.endswith("_refused")) and g["draw_3_id"] == "rai-m1r-slt-3" \
        and "refused" in g["draw_4_without_attempt"]
    res["ok"] = ok
    (STAGE / "preflight").mkdir(exist_ok=True)
    (STAGE / "preflight" / "test_rai.json").write_text(json.dumps(res, indent=1, default=str) + "\n")
    bad = {k: v for k, v in res["compare"].items() if v != "identical"}
    print(f"compared {len(res['compare'])} renders; differing: {len(bad)}")
    for k, v in bad.items():
        print(" DIFF", k, json.dumps(v)[:600])
    print("guards", json.dumps(g, default=str))
    print("ALL OK" if ok else "FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
