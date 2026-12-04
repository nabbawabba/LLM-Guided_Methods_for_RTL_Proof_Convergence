#!/usr/bin/env python3
"""Stage R CEX analysis: replay the trace's rf_ram_if INPUTS through a model of serv_rf_ram_if + serv_rf_ram and list
every cycle where a free cpu-facing output (o_ready, o_rdata0, o_rdata1) differs from what the real pair can produce.

  rana.py DIR [DIR ...]      DIR holds run.json of a Stage R consumer call; writes DIR/analysis.json, prints a summary

Model: pinned RTL, width 2, W 1 (ratio 2, CMSB 4, l2r 1), csr_regs 4, depth 576, MINI reset. Every flop starts X
(None); the testbench resets at cycle 0. RAM words start as free symbols ('m', addr, bit): the first read of a bit
fixes its value (exact, since the initial memory is free); `rdata <= i_ren ? memory[raddr] : X`;
`regzero <= !(|raddr[9:4])`; `o_rdata = rdata & ~{2{regzero}}`. A data bit is a token:
  ('c', v, why)  constant v; why = 'x0' (regzero gating), 'w' (written value), 'sh' (zero shifted into rdata0)
  ('m', a, b)    bit b of RAM word a, never written in the trace (free but must be read consistently)
  ('X',)         unknown in the real design (constrains nothing)
Laws: L-RDY (o_ready != i_wreq | rgnt), L-X0, L-RAW, L-SHIFT (constant mismatch by provenance), L-STAB (the same
free RAM bit returned with two values).
"""
import json
import os
import sys
from pathlib import Path

try:
    SITE_ROOT = os.environ.get("CIV_SITE_ROOT") or open(os.path.expanduser("~/.civ_site_root")).read().strip()
except OSError:
    SITE_ROOT = ""
if not SITE_ROOT.startswith("/"):
    raise SystemExit("set CIV_SITE_ROOT (or ~/.civ_site_root) to the absolute project root on the hosts")
sys.path.insert(0, SITE_ROOT + "/research-notes/workspace/"
                   "boundary-rfram-2026-12-01/stage-q/tools")
from q2 import cycles  # noqa: E402  (Stage Q's VCD reader, unchanged)

P = "testbench.wrapper.uut.rf_ram_if."
X = ("X",)


def val(row, name):
    v = row.get(name)
    if v is None:
        return None
    v = v.lower()
    if "x" in v or "z" in v:
        return None
    return int(v, 2)


def b(v, k):
    return None if v is None else (v >> k) & 1


def AND(*xs):
    if any(x == 0 for x in xs):
        return 0
    return None if any(x is None for x in xs) else 1


def OR(*xs):
    if any(x == 1 for x in xs):
        return 1
    return None if any(x is None for x in xs) else 0


def mux(s, a, c):  # s ? a : c
    return None if s is None else (a if s else c)


def replay(rows):
    st = dict(rgnt=None, rreq_r=None, rcnt=None, rgate=None, rtrig1=None, rdata0=[X, X], rdata1=X,
              wdata0_r=[X, X], wdata1_r=[X, X, X], wen0_r=None, wen1_r=None,
              ram_rdata=[X, X], regzero=None)
    mem = {}
    seen = {}
    out = []
    for t, row in enumerate(rows):
        i = {n: val(row, P + n) for n in ("i_rst", "i_wreq", "i_rreq", "i_wreg0", "i_wreg1", "i_wen0", "i_wen1",
                                         "i_wdata0", "i_wdata1", "i_rreg0", "i_rreg1")}
        free = {n: val(row, P + n) for n in ("o_ready", "o_rdata0", "o_rdata1")}
        cnt_en = val(row, "testbench.wrapper.uut.cpu.cnt_en")
        rcnt = st["rcnt"]
        rtrig0 = b(rcnt, 0)
        # RAM output this cycle (registered in RAM at the previous edge)
        if st["regzero"] == 1:
            ram_o = [("c", 0, "x0"), ("c", 0, "x0")]
        elif st["regzero"] == 0:
            ram_o = list(st["ram_rdata"])
        else:
            ram_o = [X, X]
        # rf_ram_if combinational outputs
        m_ready = OR(st["rgnt"], i["i_wreq"])
        m_rdata0 = st["rdata0"][0]
        m_rdata1 = X if st["rtrig1"] is None else (ram_o[0] if st["rtrig1"] else st["rdata1"])
        wcnt = None if rcnt is None else (rcnt - 4) % 32
        wtrig0, wtrig1 = st["rtrig1"], b(wcnt, 0)
        if wtrig1 is None:
            o_wdata = [X, X]
        else:
            o_wdata = list(st["wdata1_r"][0:2]) if wtrig1 else list(st["wdata0_r"])
        wreg = mux(wtrig1, i["i_wreg1"], i["i_wreg0"])
        o_waddr = None if wreg is None or wcnt is None else (wreg << 4) | (wcnt >> 1)
        o_wen = OR(AND(wtrig0, st["wen0_r"]), AND(wtrig1, st["wen1_r"]))
        rreg = mux(rtrig0, i["i_rreg1"], i["i_rreg0"])
        o_raddr = None if rreg is None or rcnt is None else (rreg << 4) | (rcnt >> 1)
        o_ren = st["rgate"]
        # compare free cpu-facing outputs
        div = []
        if t >= 1 and m_ready is not None and free["o_ready"] is not None and m_ready != free["o_ready"]:
            div.append({"port": "o_ready", "free": free["o_ready"], "model": m_ready, "law": "L-RDY",
                        "rgnt": st["rgnt"], "i_wreq": i["i_wreq"]})
        for port, tok in (("o_rdata0", m_rdata0), ("o_rdata1", m_rdata1)):
            v = free[port]
            if t < 1 or v is None or tok == X:
                continue
            if tok[0] == "c" and v != tok[1]:
                div.append({"port": port, "free": v, "model": tok[1],
                            "law": {"x0": "L-X0", "w": "L-RAW", "sh": "L-SHIFT"}[tok[2]]})
            elif tok[0] == "m":
                key = (tok[1], tok[2])
                if key in seen and seen[key][0] != v:
                    div.append({"port": port, "free": v, "model": f"first read {seen[key]}", "law": "L-STAB",
                                "word": tok[1], "reg": tok[1] >> 4, "bit": tok[2]})
                seen.setdefault(key, (v, t, port))
        out.append({"cycle": t, "cnt_en": cnt_en, "i_rst": i["i_rst"], "i_rreq": i["i_rreq"], "i_wreq": i["i_wreq"],
                    "rreg0": i["i_rreg0"], "rreg1": i["i_rreg1"], "free": free, "model_ready": m_ready,
                    "model_rdata0": list(m_rdata0) if isinstance(m_rdata0, tuple) else m_rdata0,
                    "model_rdata1": list(m_rdata1) if isinstance(m_rdata1, tuple) else m_rdata1,
                    "rcnt": rcnt, "o_raddr": o_raddr, "o_ren": o_ren, "divergences": div})
        # ---- clock edge ----
        n = dict(st)
        # RAM
        if o_wen == 1 and o_waddr is not None:
            mem[o_waddr] = [("c", tok[1], "w") if tok[0] == "c" else X for tok in o_wdata]
        elif o_wen is None:
            if o_waddr is not None:
                mem[o_waddr] = [X, X]
            else:
                mem = {a: [X, X] for a in range(576)}
        if o_ren == 1 and o_raddr is not None:
            n["ram_rdata"] = list(mem.get(o_raddr, [("m", o_raddr, 0), ("m", o_raddr, 1)]))
        else:
            n["ram_rdata"] = [X, X]
        n["regzero"] = None if o_raddr is None else int((o_raddr >> 4) == 0)
        # rf_ram_if
        if b(wcnt, 0) == 1:
            n["wen0_r"], n["wen1_r"] = i["i_wen0"], i["i_wen1"]
        elif b(wcnt, 0) is None:
            n["wen0_r"], n["wen1_r"] = None, None
        tokv = lambda v: X if v is None else ("c", v, "w")
        n["wdata0_r"] = [st["wdata0_r"][1], tokv(i["i_wdata0"])]
        n["wdata1_r"] = [st["wdata1_r"][1], st["wdata1_r"][2], tokv(i["i_wdata1"])]
        if st["rtrig1"] == 1:
            n["rdata1"] = ram_o[1]
        elif st["rtrig1"] is None:
            n["rdata1"] = X
        trig = OR(None if rcnt is None else int(rcnt == 31), i["i_rreq"])
        if trig == 1:
            n["rgate"] = i["i_rreq"]
        elif trig is None:
            n["rgate"] = None
        n["rtrig1"] = rtrig0
        if i["i_rreq"] is None or i["i_wreq"] is None:
            n["rcnt"] = None
        elif i["i_rreq"] or i["i_wreq"]:
            n["rcnt"] = 2 if i["i_wreq"] else 0
        else:
            n["rcnt"] = None if rcnt is None else (rcnt + 1) % 32
        n["rreq_r"] = i["i_rreq"]
        n["rgnt"] = st["rreq_r"]
        if rtrig0 == 1:
            n["rdata0"] = list(ram_o)
        elif rtrig0 == 0:
            n["rdata0"] = [st["rdata0"][1], ("c", 0, "sh")]
        else:
            n["rdata0"] = [X, X]
        if i["i_rst"] == 1:
            n.update(rgate=0, rgnt=0, rreq_r=0, rcnt=0)
        elif i["i_rst"] is None:
            n.update(rgate=None, rgnt=None, rreq_r=None, rcnt=None)
        st = n
    return out


def analyze(d):
    d = Path(d)
    res = json.loads((d / "run.json").read_text())
    ev = res.get("events", [])
    rep = {"dir": str(d), "run_id": res.get("run_id"), "outcome": res.get("outcome"),
           "elapsed": res.get("elapsed_seconds"),
           "cones": [{k: e.get(k) for k in ("phase", "target", "flop_names", "flop_bits", "gates",
                                            "rf_ram_if_flops", "rf_ram_flop_count")}
                     for e in ev if e.get("event") == "r_cone"],
           "properties": [{k: e.get(k) for k in ("property", "status", "trace_length", "time", "engine",
                                                 "raw_reason")} for e in ev if e.get("event") == "property"],
           "stopats": [e.get("stopats") for e in ev if e.get("event") == "h_cut" and e.get("phase") == "after"],
           "assumes": [e.get("assumes") for e in ev if e.get("event") == "h_assumes"],
           "trace_errors": [e for e in ev if e.get("event") == "h_trace_error"],
           "traces": []}
    for e in ev:
        if e.get("event") != "h_trace":
            continue
        rows = [r for _, r in cycles(Path(res["run_dir"]) / e["waveform"])]
        seq = replay(rows)
        divs = [(s["cycle"], dv) for s in seq for dv in s["divergences"]]
        laws = {}
        for c, dv in divs:
            laws.setdefault(dv["law"], []).append(c)
        insn = val(rows[-1], "testbench.wrapper.uut.cpu.gen_debug.debug.rvfi_insn")
        rep["traces"].append({
            "property": e["property"], "waveform": e["waveform"], "frames": len(rows),
            "rvfi_insn": None if insn is None else f"{insn:08x}",
            "first_divergence": divs[0] if divs else None,
            "first_divergence_used": next(((c, dv) for c, dv in divs if seq[c]["cnt_en"] == 1 or
                                           dv["port"] == "o_ready"), None),
            "laws": {k: v[:12] for k, v in laws.items()}, "n_divergences": len(divs),
            "sequence": seq})
    (d / "analysis.json").write_text(json.dumps(rep, indent=1) + "\n")
    return rep


def brief(rep):
    print("==", rep["dir"], rep["outcome"], round(rep["elapsed"] or 0, 1))
    for c in rep["cones"]:
        print("  cone", c["phase"], c["target"], c["flop_names"], c["flop_bits"], str(c["gates"])[:40],
              "rf_ram_if:", len(str(c["rf_ram_if_flops"] or "").split()), "rf_ram:", c["rf_ram_flop_count"])
    for p in rep["properties"]:
        print("  prop", p["property"].split("::")[-1], p["status"], p["trace_length"], p["time"], p["engine"])
    for tr in rep["traces"]:
        print("  trace", tr["property"].split(".")[-1], tr["frames"], "insn", tr["rvfi_insn"], "laws",
              {k: v[:6] for k, v in tr["laws"].items()}, "first", json.dumps(tr["first_divergence"]),
              "first_used", json.dumps(tr["first_divergence_used"]))
    if rep["trace_errors"]:
        print("  TRACE ERRORS", rep["trace_errors"])


if __name__ == "__main__":
    for d in sys.argv[1:]:
        brief(analyze(d))
