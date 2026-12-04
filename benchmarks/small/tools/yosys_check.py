"""Open-source sanity check for a benchmark (Yosys sat). Not part of any LLM prompt.

For one benchmark folder holding design.sv and oracle/check.json it runs:
  bmc        no assertion fails within `bmc_depth` cycles after reset
  p_alone    plain k-induction on the original assertions, up to `k_max` (expected: fails)
  helper     original assertions together with the oracle helper (expected: proved)
  wrong      a deliberately false helper (expected: caught, which shows the probe is wired)
  escape     from a hand-picked state that satisfies the assertions but cannot be reached from
             reset, and that can repeat itself under some input, the assertions fail within
             `steps` cycles (expected: violation). Such a state can be prepended any number of
             times, so plain k-induction on the assertions fails for every k: a helper is needed.
             This is the check to rely on; `p_alone` (Yosys -tempinduct) is reported for reference.

Concurrent assertions of the form  NAME: assert property (@(posedge clk) disable iff (rst) EXPR);
are rewritten to immediate assertions in a scratch copy, because open-source Yosys does not
read concurrent SVA. The benchmark's own design.sv is never modified.

Helpers refer to internal signals through a probe module bound after flattening:
  "probes": {"credits": ["u_src.credits", 5], ...}   local name -> [flattened wire, width]

Usage (from benchmarks/small): python3 tools/yosys_check.py credit_fifo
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
    """True when the first '(' closes exactly at the last character."""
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
    # check-only copy: asynchronous resets become synchronous so registers keep their names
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
{connects}
memory_map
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
    """Three Yosys sat queries from the hand-picked state S (registers in escape.init):
    1. persist: with the inputs in escape.hold and no reset, S can stay unchanged for 3 cycles
    2. safe:    while S stays unchanged, no assertion fails
    3. reach:   with free inputs, an assertion fails within escape.steps cycles
    1 and 2 give a path of any length through S on which the assertions hold, so 3 means
    plain k-induction on the assertions fails for every k."""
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
        # -tempinduct reports a base-case failure only up to the depth it reaches,
        # so the bmc check uses the larger depth and the p_alone check the k limit.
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
