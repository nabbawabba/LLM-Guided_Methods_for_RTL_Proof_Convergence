"""Prepare RTL for prompts: strip comments, optionally rename identifiers.

Why: our toy benchmarks were written with LLM help, and comments and names can
leak the answer ("credits in flight live here"). Every prompt should be built
from sanitized RTL. With --rename, identifiers become neutral names (m0, s0,
p0, u0) consistently across all files, and a mapping file is written so the
harness can translate LLM output back, or run Jasper on the renamed copy.

Usage:
  python3 tools/sanitize.py <dir with .sv files> <out dir>
  python3 tools/sanitize.py <dir with .sv files> <out dir> --rename

Kept as-is: SystemVerilog keywords, system tasks ($past, $countones), clk/rst,
and anything listed with --keep. Code inside `ifdef JASPER_FV / YOSYS_CHECK
blocks (the property P) is kept, renamed consistently.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

SV_KEYWORDS = set("""
module endmodule input output inout logic wire reg bit int integer parameter localparam
always always_ff always_comb always_latch assign begin end if else case endcase default
for generate endgenerate genvar posedge negedge or and not initial function endfunction
task endtask typedef enum struct packed signed unsigned assert assume cover property
endproperty sequence endsequence disable iff ifdef ifndef endif define include
""".split())
DEFAULT_KEEP = {"clk", "rst", "rst_n", "rst_ni", "clk_i"}


def strip_comments(src: str) -> str:
    """Remove // and /* */ comments, leaving string literals intact."""
    out, i, n = [], 0, len(src)
    while i < n:
        if src.startswith("//", i):
            j = src.find("\n", i)
            i = n if j < 0 else j
        elif src.startswith("/*", i):
            j = src.find("*/", i + 2)
            i = n if j < 0 else j + 2
        elif src[i] == '"':
            j = i + 1
            while j < n and src[j] != '"':
                j += 2 if src[j] == "\\" else 1
            out.append(src[i:j + 1])
            i = j + 1
        else:
            out.append(src[i])
            i += 1
    text = "".join(out)
    text = re.sub(r"[ \t]+\n", "\n", text)          # trailing spaces left by comments
    return re.sub(r"\n{3,}", "\n\n", text).strip() + "\n"


DECL_PATTERNS = {
    "m": r"\bmodule\s+([A-Za-z_]\w*)",                                   # module names
    "p": r"\b(?:parameter|localparam)\s+(?:(?:int|bit|logic|integer)\s+)?(?:(?:unsigned|signed)\s+)?"
         r"(?:\[[^\]]*\]\s*)*([A-Za-z_]\w*)",
    "s": r"\b(?:input|output|inout|logic|wire|reg)\b(?:\s+(?:logic|wire|reg|signed|unsigned))*"
         r"\s*(?:\[[^\]]*\]\s*)*([A-Za-z_]\w*(?:\s*,\s*[A-Za-z_]\w*)*)",
    "u": r"^\s*(?!(?:if|for|case|while|assert|assume|cover|always\w*)\b)[A-Za-z_]\w*"
         r"(?:\s*#\s*\((?:[^()]|\([^()]*\))*\))?\s+([A-Za-z_]\w*)\s*\(",       # instances
    "g": r"\bbegin\s*:\s*([A-Za-z_]\w*)",                                 # generate block labels
    "a": r"^\s*([A-Za-z_]\w*)\s*:\s*(?:assert|assume|cover)\b",           # assertion labels
    "e": r"\benum\b[^{]*\{([^}]*)\}",                                     # enum literals
    "t": r"\btypedef\b[^;]*?\}\s*([A-Za-z_]\w*)\s*;",                      # typedef names
}


def collect_identifiers(sources: list[str], keep: set[str]) -> dict[str, str]:
    mapping: dict[str, str] = {}
    counters = {k: 0 for k in DECL_PATTERNS}
    for kind, pat in DECL_PATTERNS.items():
        for src in sources:
            for m in re.finditer(pat, src, flags=re.MULTILINE):
                for name in re.split(r"\s*,\s*", m.group(1).strip()):
                    name = name.split("=")[0].strip()
                    if name in SV_KEYWORDS or name in keep or name in mapping:
                        continue
                    mapping[name] = f"{kind}{counters[kind]}"
                    counters[kind] += 1
    return mapping


def rename(src: str, mapping: dict[str, str]) -> str:
    if not mapping:
        return src
    pat = re.compile(r"(?<![\w$`])(" + "|".join(map(re.escape, sorted(mapping, key=len, reverse=True))) + r")(?!\w)")
    return pat.sub(lambda m: mapping[m.group(1)], src)


def sanitize_dir(src_dir: Path, out_dir: Path, do_rename: bool, keep: set[str]) -> dict[str, str]:
    files = sorted(p for p in src_dir.iterdir() if p.suffix in {".sv", ".v", ".svh"})
    stripped = {p.name: strip_comments(p.read_text()) for p in files}
    mapping = collect_identifiers(list(stripped.values()), keep) if do_rename else {}
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, text in stripped.items():
        new_name = name
        if do_rename:
            stem = Path(name).stem
            new_name = mapping.get(stem, stem) + Path(name).suffix
        (out_dir / new_name).write_text(rename(text, mapping))
    if do_rename:
        (out_dir / "rename_map.json").write_text(json.dumps(mapping, indent=2) + "\n")
    return mapping


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("src_dir", type=Path)
    ap.add_argument("out_dir", type=Path)
    ap.add_argument("--rename", action="store_true", help="also rename identifiers")
    ap.add_argument("--keep", nargs="*", default=[], help="identifiers to leave unchanged")
    args = ap.parse_args()
    mapping = sanitize_dir(args.src_dir, args.out_dir, args.rename, DEFAULT_KEEP | set(args.keep))
    print(f"wrote {args.out_dir}" + (f" ({len(mapping)} identifiers renamed)" if args.rename else ""))


if __name__ == "__main__":
    main()
