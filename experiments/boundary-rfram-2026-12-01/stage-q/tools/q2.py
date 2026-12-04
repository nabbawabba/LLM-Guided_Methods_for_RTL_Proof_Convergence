#!/usr/bin/env python3
"""Stage Q2: single-instance helpers proved on their module alone (provider style), no model call.

  q2.py prepare            reads $NOTES/q1.json, writes $OUT/q2/<module>-<variant>/script.tcl + plan.json
  q2.py analyze            reads each run.json (written by q2run.sh), parses CEX VCDs, writes $OUT/q2/summary.json

Model per call: `analyze` = the prepared job's own analyze line (same defines and sources as every earlier provider
proof), `elaborate -top <module>` with its default parameters (= the connected instance's parameters, read back and
emitted), clock = the module clock. Variants:
  F   provider style: `reset -init_state empty.init` (every flop X, every input free, including i_rst)
  R   `reset -expression i_rst` (the module's own reset applied; afterwards every input free, i_rst too)
  RE  R plus the wrapper's ORIGINAL environment assumptions restated on this module's own ports where the port is the
      top-level signal itself: state  : (i_rst || !o_ibus_cyc) -> !i_ibus_ack ; (i_rst || !o_dbus_cyc) -> !i_dbus_ack
                                       (o_ibus_cyc / o_dbus_cyc are the bus cyc outputs, i_*_ack the bus inputs)
                                csr    : i_mtip == 0           (wrapper ties i_timer_irq to 1'b0)
                                debug  : (i_rst || !i_ibus_cyc) -> !i_ibus_ack
      Nothing about CPU-internal inputs (rf_ready, decode outputs, csr irq for state) is assumed in any variant.
Each helper: its own assertion, `civ::prove` alone with a 120 s limit. A CEX trace is saved as VCD with every input,
output and flop of the module.
"""
import hashlib
import json
import os
import re
import sys
from pathlib import Path

FP = Path(os.environ["FP"])
OUT = Path(os.environ["OUT"])
NOTES = Path(os.environ["NOTES"])
PREPARED = FP / "artifacts/boundary-rfram-20261201/stage-a/a1/serv_insn_add/job/prepared"
EMPTY_INIT = FP / "worktrees/rfram-stagem-1b2a138/benchmarks/pilot/serv_hierarchy/empty.init"
MODULES = {"state": ("serv_state", "i_clk"), "csr": ("serv_csr", "i_clk"), "debug": ("serv_debug", "i_clk")}
ENV = {"state": ["(i_rst || !o_ibus_cyc) -> !i_ibus_ack", "(i_rst || !o_dbus_cyc) -> !i_dbus_ack"],
       "csr": ["i_mtip == 1'b0"],
       "debug": ["(i_rst || !i_ibus_cyc) -> !i_ibus_ack"]}
VARIANTS = ("F", "R", "RE")
SIG = re.compile(r"wrapper\.uut\.[A-Za-z0-9_.]+")
LIMIT = 120


def sha(b):
    return hashlib.sha256(b).hexdigest()


def localize(row):
    expr = row["expression"]
    for s in sorted(row["signals"], key=len, reverse=True):
        if s in row["reset_signals"]:
            expr = expr.replace(s, "i_rst")
        else:
            expr = expr.replace(s, row["local_names"][s])
    if SIG.search(expr):
        raise SystemExit(f"unlocalized name left in {expr}")
    return expr


def script(module, variant, helpers):
    top, clk = MODULES[module]
    q = lambda p: '"' + str(p) + '"'
    L = [f"analyze -sv +incdir+{q(PREPARED)} +define+FORMAL +define+YOSYS_SLANG {q(PREPARED / 'design.sv')}",
         f"elaborate -top {top}",
         f"clock {clk}",
         f"reset -init_state {q(EMPTY_INIT)}" if variant == "F" else "reset -expression i_rst",
         "foreach {n v} [get_design_info -list parameter -silent] { civ::emit [dict create event q2_parameter name $n value $v] }",
         "set q2_in [get_design_info -list input -silent]",
         "set q2_out [get_design_info -list output -silent]",
         "set q2_flop [get_design_info -list flop -silent]",
         "civ::emit [dict create event q2_context module " + top + " variant " + variant +
         " inputs $q2_in outputs $q2_out flops $q2_flop stopats [stopat -list -silent]"
         " x_bits [llength [get_reset_info -x_value -bit_blast]]]"]
    if variant == "RE":
        for k, a in enumerate(ENV[module]):
            L.append(f"assume -name q2_env_{k} {{{a}}}")
    L.append("civ::emit [dict create event q2_assumes assumes [get_property_list -include {type assume}]]")
    for h in helpers:
        L.append(f"assert -name q2_{h['key']} {{{h['local']}}}")
    L += [f"set_prove_time_limit {LIMIT}s",
          "civ::emit [dict create event proof_policy prove_time_limit [get_prove_time_limit] engine_mode [get_engine_mode]]",
          "set q2_sigs [concat $q2_in $q2_out $q2_flop]"]
    for h in helpers:
        n = f"q2_{h['key']}"
        L += [f"civ::prove {n} q2_local",
              f"if {{[get_property_info -list status {n}] eq {{cex}}}} {{",
              f"    if {{[catch {{",
              f"        visualize -violation -property {n}",
              f"        foreach s $q2_sigs {{ catch {{visualize -add_sig $s}} }}",
              f"        visualize -save -vcd {n}.vcd -force",
              f"        civ::emit [dict create event q2_trace property {n} waveform {n}.vcd]",
              f"    }} m]}} {{ civ::emit [dict create event q2_trace_error property {n} message $m] }}",
              "}"]
    L.append("report -json -file q2-native.json")
    return ("\n".join(L) + "\n").encode()


def prepare():
    q1 = json.loads((NOTES / "q1.json").read_text())
    norm = lambda e: re.sub(r"\s+", "", e)
    groups, seen = {}, {}
    for r in q1["rows"]:
        if not r["single_instance"]:
            continue
        k = norm(r["expression"])
        if k in seen:
            seen[k]["occurrences"].append(f"{r['case']}:{r['id']}:{r['origin']}")
            continue
        h = {"key": f"{r['case']}_{r['id']}", "module": r["single_instance"], "expression": r["expression"],
             "local": localize(r), "ports_only": r["ports_only"],
             "occurrences": [f"{r['case']}:{r['id']}:{r['origin']}"]}
        seen[k] = h
        groups.setdefault(r["single_instance"], []).append(h)
    plan = {"helpers": groups, "variants": VARIANTS, "env": ENV, "limit_s": LIMIT, "prepared": str(PREPARED),
            "empty_init": str(EMPTY_INIT), "tool_sha256": sha(Path(__file__).read_bytes()), "calls": []}
    for m, hs in groups.items():
        for v in VARIANTS:
            d = OUT / "q2" / f"{m}-{v}"
            d.mkdir(parents=True, exist_ok=False)
            s = script(m, v, hs)
            (d / "script.tcl").write_bytes(s)
            plan["calls"].append({"module": m, "variant": v, "dir": str(d), "script_sha256": sha(s),
                                  "n_helpers": len(hs), "watchdog": LIMIT * len(hs) + 300})
    (OUT / "q2" / "plan.json").write_text(json.dumps(plan, indent=1) + "\n")
    for c in plan["calls"]:
        print(c["module"], c["variant"], c["n_helpers"], c["watchdog"], c["dir"])


def vcd(path):
    """Minimal VCD reader -> (names {id: fullname}, changes [(time, id, value)])."""
    names, scope, changes, t = {}, [], [], 0
    defs = True
    for line in Path(path).read_text().splitlines():
        w = line.split()
        if not w:
            continue
        if defs:
            if w[0] == "$scope":
                scope.append(w[2])
            elif w[0] == "$upscope":
                scope.pop()
            elif w[0] == "$var":
                names.setdefault(w[3], []).append(".".join(scope + [w[4]]))
            elif w[0] == "$enddefinitions":
                defs = False
            continue
        if w[0].startswith("#"):
            t = int(w[0][1:])
        elif w[0][0] in "bBrR":
            changes.append((t, w[1], w[0][1:]))
        elif w[0][0] in "01xXzZ":
            changes.append((t, w[0][1:], w[0][0]))
    return names, changes


def cycles(path):
    """Per-cycle values (full dotted names): the value present at every other VCD timestamp (one clock period
    = two timestamps in Jasper's export: #0, #5, #10 ... with period 10)."""
    names, ch = vcd(path)
    times = sorted({t for t, _, _ in ch})
    step = (times[1] - times[0]) if len(times) > 1 else 1
    val, out, k = {}, [], 0
    by_t = {}
    for t, i, v in ch:
        by_t.setdefault(t, []).append((i, v))
    for t in times:
        for i, v in by_t[t]:
            val[i] = v
        if (t - times[0]) % (2 * step) == 0:
            out.append((t, {n: val[i] for i, ns in names.items() if i in val for n in ns}))
    return out


def analyze():
    plan = json.loads((OUT / "q2" / "plan.json").read_text())
    summary = []
    for c in plan["calls"]:
        d = Path(c["dir"])
        rj = d / "run.json"
        if not rj.exists():
            summary.append({"module": c["module"], "variant": c["variant"], "status": "not_run"})
            continue
        res = json.loads(rj.read_text())
        ev = res.get("events", [])
        props = {e["property"]: e for e in ev if e.get("event") == "property"}
        traces = {e["property"]: e["waveform"] for e in ev if e.get("event") == "q2_trace"}
        ctx = [e for e in ev if e.get("event") == "q2_context"]
        for h in plan["helpers"][c["module"]]:
            n = f"q2_{h['key']}"
            p = next((v for k, v in props.items() if k.endswith(n)), None)
            rec = {"module": c["module"], "variant": c["variant"], "key": h["key"], "occurrences": h["occurrences"],
                   "local": h["local"], "ports_only": h["ports_only"], "outcome": res.get("outcome"),
                   "status": p.get("status") if p else None, "trace_length": p.get("trace_length") if p else None,
                   "time": p.get("time") if p else None, "engine": p.get("engine") if p else None,
                   "run_id": res.get("run_id")}
            w = next((v for k, v in traces.items() if k.endswith(n)), None)
            if w:
                try:
                    rows = cycles(Path(res["run_dir"]) / w)
                    rec["trace"] = [{n.split(".")[-1] if n.count(".") == 1 else n: v for n, v in r.items()}
                                    for _, r in rows]
                except Exception as exc:  # recorded, never hidden
                    rec["trace_error"] = str(exc)
            summary.append(rec)
        if ctx:
            summary.append({"module": c["module"], "variant": c["variant"], "context": {
                k: ctx[0].get(k) for k in ("inputs", "outputs", "flops", "stopats", "x_bits")},
                "elapsed": res.get("elapsed_seconds"), "outcome": res.get("outcome")})
    (OUT / "q2" / "summary.json").write_text(json.dumps(summary, indent=1) + "\n")
    for s in summary:
        if "key" in s:
            print(s["module"], s["variant"], s["key"], s["status"], s["trace_length"], s["time"])


if __name__ == "__main__":
    {"prepare": prepare, "analyze": analyze}[sys.argv[1]]()
