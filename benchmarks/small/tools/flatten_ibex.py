"""Build ibex_prefetch/design.sv from a pinned lowRISC Ibex checkout.

Transformations, nothing else:
  - comments removed (they explain intent and could hint at helpers)
  - `include "prim_assert.sv" removed; each `ASSERT(name, prop) replaced by the plain
    assertion it expands to with the standard lowRISC macros:
        name: assert property (@(posedge clk_i) disable iff (!rst_ni) (prop));
  - `ifdef DII_SIM blocks resolved to their `else branch (the normal build)
Usage (from benchmarks/small): python3 tools/flatten_ibex.py <ibex-checkout> ibex_prefetch/design.sv tools/ibex_wrapper.sv
"""
import re, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from strip_comments import strip_comments

def resolve_dii(src):
    return re.sub(r"`ifdef DII_SIM.*?`else(.*?)`endif", r"\1", src, flags=re.S)

def expand_assert(src):
    def repl(m):
        name, prop = m.group(1), " ".join(m.group(2).split())
        return f"{name}: assert property (@(posedge clk_i) disable iff (!rst_ni) ({prop}));"
    return re.sub(r"`ASSERT\(\s*(\w+)\s*,\s*(.*?)\)\s*\n", lambda m: repl(m) + "\n", src, flags=re.S)

def main():
    ibex, out, wrapper = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
    parts = []
    for f in ("ibex_fetch_fifo.sv", "ibex_prefetch_buffer.sv"):
        s = (ibex / "rtl" / f).read_text()
        s = strip_comments(s)
        s = s.replace('`include "prim_assert.sv"', "")
        s = resolve_dii(s)
        s = expand_assert(s)
        if "`" in s:
            raise SystemExit(f"unexpanded macro left in {f}")
        parts.append(s.strip() + "\n")
    parts.append(wrapper.read_text())
    out.write_text("\n".join(parts))

if __name__ == "__main__":
    main()
