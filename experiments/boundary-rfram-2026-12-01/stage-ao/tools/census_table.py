#!/usr/bin/env python3
"""Markdown census table from cti_census.py --json output.  Usage: python3 -I census_table.py census.json"""
import json, sys
from collections import Counter

# Hand-written one-line readings of what was proposed in the class (a) rounds (from the stored rationales).
PHRASE = {
    ("ae-g-bge-5", 2): "empty answer (no candidate)",
    ("ae-g-sb-5", 1): "no timer interrupt; counter one-hot / not counting while valid",
    ("ae-g-sb-5", 2): "decode fields equal rvfi_insn; o_ibus_adr shift tracks debug.pc (high bits)",
    ("ag-g-bge-6", 2): "no fetch during execution; debug.pc == o_ibus_adr when idle",
    ("ag-g-bge-7", 3): "PC word aligned (pc & 3 == 0, ibus_adr & 3 == 0 when idle); aligned during shift",
    ("ag-g-bge-8", 2): "fetch pending implies counter idle; jump flag implies branch in stage 2",
    ("ag-g-bge-9", 2): "counter one-hot and no fetch during execution; shift tracks debug.pc (quotes pc=0x55555556)",
    ("ak-g-jalr-6", 1): "retire resets state (o_cnt 0, ibus_cyc); no interrupt",
    ("ak-g-jalr-6", 3): "decode fields equal rvfi_insn; misalign-trap flag only in trap stage",
    ("ak-g-jalr-6", 4): "JALR trap flag iff target (rs1+imm) bit 1 set",
    ("ak-g-jalr-7", 1): "counter one-hot; rvfi_valid implies o_cnt == 0",
    ("ak-g-jalr-7", 3): "decode opcode/funct3 equal rvfi_insn (two forms)",
    ("ak-g-jalr-7", 4): "no new interrupt",
}


def main():
    rows = json.load(open(sys.argv[1]))
    order = {"stage-ae": 0, "stage-ag": 1, "stage-aj": 2, "stage-ak": 3}
    rows.sort(key=lambda r: (order.get(r["stage"], 9), r["cell"], r["round"]))
    print("| stage | cell | round | target | class | debug.pc shown | pc&3 / adr&3 on prefix frames | c2 holds | proposed | PC-low-bit candidate |")
    print("|---|---|---|---|---|---|---|---|---|---|")
    for r in rows:
        pre = [f for f in r["frames"] if f["role"] == "prefix"]
        lows = ", ".join(f"{'?' if f['pc_low'] is None else f['pc_low']}/{f['adr_low']}" for f in pre)
        c2 = "?" if any(f["c2_holds"] is None for f in pre) else ("yes" if all(f["c2_holds"] for f in pre) else "no")
        shown = "binary, 32 bit, every frame" if r["pc_shown"] else "absent (not exported, not in vocabulary)"
        prop = PHRASE.get((r["cell"], r["round"])) or ", ".join(c["id"] for c in r["candidates"]) or "(none)"
        pcrel = "yes" if any(":pc&3" in h or ":adr&3" in h or "bit select" in h or "pc%4" in h for h in r["pc_related"]) else "no"
        tgt = "RD" if "rd" in r["target"] else "PC"
        print(f"| {r['stage'][6:].upper()} | {r['cell']} | {r['round']} | {tgt} | {r['class']} | {shown} | {lows} | {c2} | {prop} | {pcrel} |")
    print()
    c = Counter(r["class"] for r in rows)
    print("Counts by class:", dict(sorted(c.items())), "total", len(rows))


if __name__ == "__main__":
    main()
