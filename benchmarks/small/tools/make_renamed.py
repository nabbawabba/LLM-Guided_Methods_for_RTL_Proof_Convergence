"""Write design_renamed.sv and case_renamed.json for a benchmark (names neutralized).
The name map goes to oracle/rename_map.json, which is never shown to the LLM.
Usage (from benchmarks/small): python3 tools/make_renamed.py <name>
"""
import json, sys, tempfile, shutil
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from sanitize import sanitize_dir, DEFAULT_KEEP

bench = Path(sys.argv[1])
case = json.loads((bench / "case.json").read_text())
with tempfile.TemporaryDirectory() as t:
    src, out = Path(t) / "src", Path(t) / "out"
    src.mkdir(); shutil.copy(bench / "design.sv", src / "design.sv")
    mapping = sanitize_dir(src, out, True, DEFAULT_KEEP)
    (bench / "design_renamed.sv").write_text((out / "design.sv").read_text())
(bench / "oracle" / "rename_map.json").write_text(json.dumps(mapping, indent=2) + "\n")
renamed = dict(case, rtl="design_renamed.sv", top=mapping.get(case["top"], case["top"]),
               target=mapping.get(case["target"], case["target"]))
(bench / "case_renamed.json").write_text(json.dumps(renamed, indent=2) + "\n")
print(bench.name, len(mapping), "identifiers renamed; top", renamed["top"], "target", renamed["target"])
