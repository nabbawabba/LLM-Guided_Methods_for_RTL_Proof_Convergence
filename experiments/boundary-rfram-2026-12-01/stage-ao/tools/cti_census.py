#!/usr/bin/env python3
"""Stage AO census: was the misaligned PC visible in the CTI shown to the LLM, and what did it propose?

Offline only. Reads copies of the stored helper-round records (prompt.txt and *response.json per round),
laid out as on the server under <root>/<stage>/global/<case>/<cell>/. Usage:
    python3 -I cti_census.py <root> [--json out.json]
For each round: parses the evidence JSON in the prompt, reads debug.pc, ctrl.o_ibus_adr and the counter
signals on every frame of context.trace, evaluates the alignment helper c5 (h_pc_aligned) and the counter
helper c2 (h_counter_fetch_idle) from Stage AL on each prefix frame, and scans the response candidates for
any PC / alignment mention.
"""
import json, re, sys
from pathlib import Path

ROUND = {"model": 1, "child-model": 2, "batch3-model": 3, "batch4-model": 4, "batch5-model": 5}
RESP = {1: "response.json", 2: "child-response.json", 3: "batch3-response.json", 4: "batch4-response.json",
        5: "batch5-response.json"}
P = "wrapper.uut.cpu."
PC, ADR = P + "gen_debug.debug.pc", P + "ctrl.o_ibus_adr"
PCEN, RST = P + "state.o_ctrl_pc_en", "wrapper.uut.i_rst"
CNT_LSB, CNT, IBUS = P + "state.gen_cnt_w_eq_1.cnt_lsb", P + "state.o_cnt", P + "state.ibus_cyc"
INIT, RVALID = P + "state.init_done", P + "gen_debug.debug.rvfi_valid"

C2 = ("wrapper.uut.i_rst || (((wrapper.uut.cpu.state.gen_cnt_w_eq_1.cnt_lsb & (wrapper.uut.cpu.state.gen_cnt_w_eq_1.cnt_lsb - 1)) == 0) "
      "&& (!wrapper.uut.cpu.state.ibus_cyc || (wrapper.uut.cpu.state.gen_cnt_w_eq_1.cnt_lsb == 0 && !wrapper.uut.cpu.state.init_done "
      "&& (wrapper.uut.cpu.gen_debug.debug.rvfi_valid || wrapper.uut.cpu.gen_debug.debug.pc == wrapper.uut.cpu.ctrl.o_ibus_adr))))")

PC_PATTERNS = [
    (r"debug\.pc\s*&\s*(3|2'b11|32'h3|'h3)", "pc&3"),
    (r"o_ibus_adr\s*&\s*(3|2'b11|32'h3|'h3)", "adr&3"),
    (r"(debug\.pc|o_ibus_adr|rvfi_pc_\w+)\s*\[\s*[01]\s*(:\s*0\s*)?\]", "pc bit select [1:0]"),
    (r"(debug\.pc|o_ibus_adr|rvfi_pc_\w+)\s*%\s*4", "pc%4"),
    (r"(debug\.pc|o_ibus_adr)\s*<<\s*30|(debug\.pc|o_ibus_adr)\s*&\s*1\b", "other low-bit form"),
]


def val(raw):
    if raw is None or any(c not in "01" for c in raw):
        return None
    return int(raw, 2)


def eval_c2(frame):
    """Evaluate C2 on one frame; None when a value is unknown."""
    names = sorted(set(re.findall(r"wrapper\.uut\.[A-Za-z0-9_.]+", C2)), key=len, reverse=True)
    env, expr = {}, C2
    for i, n in enumerate(names):
        v = val(frame.get(n))
        if v is None:
            return None
        env[f"v{i}"] = v
        expr = expr.replace(n, f"v{i}")
    expr = expr.replace("&&", " and ").replace("||", " or ")
    expr = re.sub(r"!(?!=)", " not ", expr)
    return bool(eval(expr, {}, env))


def first_json(text):
    i = text.find("{")
    return json.JSONDecoder().raw_decode(text[i:])[0]


def round_record(prompt_path):
    text = prompt_path.read_text()
    ctx = first_json(text)["context"]
    tr = ctx["trace"]
    frames = tr["frames"]
    roles = tr["frame_roles"]
    shown = {}
    per = []
    for fr, role in zip(frames, roles):
        di = dict(fr["dut_internal"]); di.update(fr.get("target_and_boundary", {}))
        pc, adr, pcen, rst = val(di.get(PC)), val(di.get(ADR)), val(di.get(PCEN)), val(di.get(RST))
        c5 = None
        if None not in (pc, adr, pcen, rst):
            c5 = bool(rst) or ((pc & 3) == 0 and (bool(pcen) or (adr & 3) == 0))
        per.append({"frame": fr["frame"], "role": role, "pc": di.get(PC), "adr": di.get(ADR),
                    "pc_low": None if pc is None else pc & 3, "adr_low": None if adr is None else adr & 3,
                    "pc_en": pcen, "rst": rst, "cnt": di.get(CNT), "cnt_lsb": di.get(CNT_LSB),
                    "ibus_cyc": di.get(IBUS), "init_done": di.get(INIT), "rvfi_valid": di.get(RVALID),
                    "c5_holds": c5, "c2_holds": eval_c2(di)})
        shown = {PC: PC in fr["dut_internal"], ADR: ADR in fr["dut_internal"]}
    nsig = len(frames[0]["dut_internal"])
    prefix = [f for f in per if f["role"] == "prefix"]
    if any(f["c5_holds"] is None for f in prefix):
        klass = "d"
    elif any(f["c5_holds"] is False for f in prefix):
        klass = "a" if all(shown.values()) else "b"
    else:
        klass = "c"
    ref = ctx.get("refinement") or {}
    assumed = [h.get("id") for h in (ref.get("metadata") or {}).get("assumed_helpers", [])]
    prior = [(a.get("id"), a.get("verdict")) for a in ctx.get("prior_attempts", [])]
    return {"class": klass, "frames": per, "n_signals_per_frame": nsig, "n_frames": len(frames),
            "pc_shown": shown[PC], "adr_shown": shown[ADR], "values_note": tr.get("values"),
            "target": ctx["target"]["property"].split(".")[-1] if isinstance(ctx["target"].get("property"), str) else None,
            "violation": ctx["target"].get("violation"), "assumed_helpers": assumed, "prior_attempts": prior,
            "prompt_bytes": len(text), "trace_json_bytes": len(json.dumps(tr)),
            "sources_bytes": len(json.dumps(ctx.get("sources", {}))),
            "vocab_bytes": len(json.dumps(ctx.get("vocabulary", {})))}


def pc_mentions(cands):
    hits = []
    for c in cands:
        expr = c.get("expression", "")
        for pat, label in PC_PATTERNS:
            if re.search(pat, expr):
                hits.append(f"{c.get('id')}:{label}")
        if re.search(r"align", (c.get("id", "") + " " + c.get("rationale", "")), re.I):
            hits.append(f"{c.get('id')}:mentions 'align'")
    return sorted(set(hits))


def main():
    root = Path(sys.argv[1])
    rows = []
    for prompt in sorted(root.glob("*/global/*/*/*/prompt.txt")):
        mdir = prompt.parent
        rnd = ROUND[mdir.name]
        cell = mdir.parent
        rec = round_record(prompt)
        resp_path = cell / RESP[rnd]
        cands = json.loads(resp_path.read_text()).get("candidates", []) if resp_path.exists() else None
        rec.update({"stage": cell.parts[-4], "cell": cell.name, "round": rnd,
                    "candidates": [{"id": c.get("id"), "expression": c.get("expression"),
                                    "rationale": c.get("rationale")} for c in (cands or [])],
                    "pc_related": pc_mentions(cands or []),
                    "pc_mentioned_anywhere": any("debug.pc" in c.get("expression", "") for c in (cands or []))})
        rows.append(rec)
    out = sys.argv[sys.argv.index("--json") + 1] if "--json" in sys.argv else None
    if out:
        Path(out).write_text(json.dumps(rows, indent=1))
    for r in rows:
        pre = [f for f in r["frames"] if f["role"] == "prefix"]
        lows = " ".join(f"f{f['frame']}:pc{f['pc_low']}/adr{f['adr_low']}/en{f['pc_en']}/c5={int(f['c5_holds']) if f['c5_holds'] is not None else '?'}/c2={int(f['c2_holds']) if f['c2_holds'] is not None else '?'}" for f in pre)
        print(f"{r['cell']:14s} r{r['round']} {r['target']!s:4s} cls={r['class']} nf={r['n_frames']} nsig={r['n_signals_per_frame']} {lows} | "
              f"{[c['id'] for c in r['candidates']]} | pc-rel={r['pc_related']}")


if __name__ == "__main__":
    main()
