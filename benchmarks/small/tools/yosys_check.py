"""Yosys sanity checks for one benchmark: bmc, p_alone, helper, wrong, escape.

Usage (from benchmarks/small): python3 tools/yosys_check.py <name>
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

PORTS = ".clk, .rst"
CONCURRENT = re.compile(
    r"(\w+)\s*:\s*(assert|assume)\s+property\s*\(\s*@\(posedge\s+(\w+)\)\s*disable\s+iff\s*\((!?\w+)\)\s*(.*?)\);",
    re.S)


def wraps(expr: str) -> bool:
    if not (expr.startswith("(") and expr.endswith(")")):
        return False
    depth = 0
    for i, ch in enumerate(expr):
        depth += ch == "("
        depth -= ch == ")"
        if depth == 0:
            return i == len(expr) - 1
    return False


def to_immediate(src: str) -> str:
    def repl(m):
        _name, kind, _clk, rst, expr = m.groups()
        expr = " ".join(expr.split())
        if wraps(expr):
            expr = expr[1:-1]
        if "|->" in expr:
            a, b = expr.split("|->", 1)
            expr = f"!({a.strip()}) || ({b.strip()})"
        return f"always_comb if (!({rst})) {kind} ({expr});"
    # async resets -> sync so register names survive
    src = re.sub(r"\s+or\s+negedge\s+\w+", "", src)
    out, n = CONCURRENT.subn(repl, src)
    if n == 0:
        raise SystemExit("no concurrent assertion found to rewrite")
    return out


def probe_module(probes: dict, expr: str) -> str:
    ports = ", ".join(f"input logic [{w - 1}:0] {name}" for name, (_, w) in probes.items())
    return (f"module yc_probe(input logic clk, input logic rst, {ports});\n"
            f"  always_comb if (!rst) assert ({expr});\nendmodule\n")


def probe_ports(cfg):
    clk, rst = cfg.get("clock", "clk"), cfg.get("reset", "rst")
    rst_expr = f"!{rst}" if cfg.get("reset_active_low") else rst
    return f".clk({clk}), .rst({rst_expr})"


def add_probe_instance(src: str, top: str) -> str:
    m = re.search(rf"module\s+{top}\b.*?\);", src, re.S)
    if not m:
        raise SystemExit(f"top module {top} not found")
    end = src.find("endmodule", m.end())
    return src[:end] + "  yc_probe yc_h (" + PORTS + ");\n" + src[end:]


def on(cfg):
    return 0 if cfg.get("reset_active_low") else 1


def off(cfg):
    return 1 - on(cfg)


def run(work: Path, design: str, cfg: dict, k: int, helper_expr: str | None) -> str:
    top, params = cfg["top"], cfg.get("params", {})
    src = to_immediate(design)
    connects = ""
    if helper_expr is not None:
        global PORTS
        PORTS = probe_ports(cfg)
        src = add_probe_instance(src, top) + probe_module(cfg["probes"], helper_expr)
        connects = "\n".join(f"connect -set yc_h.{n} {wire}" for n, (wire, _) in cfg["probes"].items())
    (work / "d.sv").write_text(src)
    chparam = " ".join(f"-set {k_} {v}" for k_, v in params.items())
    script = f"""read_verilog -sv -formal d.sv
{"chparam " + chparam + " " + top if chparam else ""}
prep -top {top}
flatten
memory_map
{connects}
chformal -lower
opt -fast
async2sync
sat -tempinduct -prove-asserts -set-assumes -set-at 1 {cfg.get("reset", "rst")} {on(cfg)} -seq 1 -maxsteps {k}
"""
    (work / "c.ys").write_text(script)
    res = subprocess.run(["yowasp-yosys", "c.ys"], cwd=work, capture_output=True, text=True, timeout=900)
    log = res.stdout + res.stderr
    if "ERROR" in log:
        raise SystemExit(log[-3000:])
    if "Induction step proven: SUCCESS" in log:
        return "proved"
    if "model found for base case" in log:
        return "base_case_fails"
    if "Reached maximum number of time steps" in log:
        return f"not_inductive_up_to_k={k}"
    return "unknown"


def run_escape(work: Path, design: str, cfg: dict) -> str:
    top, params, esc = cfg["top"], cfg.get("params", {}), cfg["escape"]
    (work / "d.sv").write_text(to_immediate(design))
    chparam = " ".join(f"-set {k_} {v}" for k_, v in params.items())
    rst = cfg.get("reset", "rst")
    inits = " ".join(f"-set-init {r} {v}" for r, v in esc["init"].items())
    def keep(n):
        return " ".join(f"-set-at {i} {r} {v}" for i in range(2, n + 1) for r, v in esc["init"].items())
    def hold(n):
        return " ".join(f"-set-at {i} {x} {v}" for i in range(1, n + 1) for x, v in esc["hold"].items())
    def no_reset(n):
        return " ".join(f"-set-at {i} {rst} {off(cfg)}" for i in range(1, n + 1))
    script = f"""read_verilog -sv -formal d.sv
{"chparam " + chparam + " " + top if chparam else ""}
prep -top {top}
flatten
memory_map
chformal -lower
opt -fast
async2sync
sat -seq 3 -set-assumes {inits} {keep(3)} {hold(3)} {no_reset(3)}
sat -seq 3 -prove-asserts -set-assumes {inits} {keep(3)} {hold(3)} {no_reset(3)}
sat -seq {esc["steps"]} -prove-asserts -set-assumes {inits} {no_reset(esc["steps"])}
"""
    (work / "e.ys").write_text(script)
    res = subprocess.run(["yowasp-yosys", "e.ys"], cwd=work, capture_output=True, text=True, timeout=900)
    log = res.stdout + res.stderr
    if "ERROR" in log:
        raise SystemExit(log[-3000:])
    found = re.findall(r"SAT (?:proof|solving) finished - (no model found|model found)", log)
    if len(found) != 3:
        return f"unknown:{found}"
    persist, safe, reach = found[0] == "model found", found[1] == "no model found", found[2] == "model found"
    return "violation_reachable" if (persist and safe and reach) else f"unexpected:persist={persist},safe={safe},reach={reach}"


def main() -> None:
    bench = Path(sys.argv[1]).resolve()
    cfg = json.loads((bench / "oracle" / "check.json").read_text())
    design = (bench / "design.sv").read_text()
    results = {}
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        results["bmc"] = run(work, design, cfg, cfg["bmc_depth"], None)
        results["p_alone"] = run(work, design, cfg, cfg["k_max"], None)
        results["helper"] = run(work, design, cfg, 2, cfg["helper"])
        results["wrong"] = run(work, design, cfg, cfg["bmc_depth"], cfg["wrong_helper"])
        results["escape"] = run_escape(work, design, cfg)
    ok = (results["bmc"] != "base_case_fails" and results["escape"] == "violation_reachable"
          and results["helper"] == "proved" and results["wrong"] == "base_case_fails")
    print(json.dumps({"benchmark": bench.name, "params": cfg.get("params", {}), **results,
                      "as_expected": ok}, indent=2))
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
