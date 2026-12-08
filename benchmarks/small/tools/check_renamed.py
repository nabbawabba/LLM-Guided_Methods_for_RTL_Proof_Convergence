"""Check a benchmark's renamed variant: slang parse plus the same Yosys checks with names mapped.
Usage (from benchmarks/small): python3 tools/check_renamed.py <name>
"""
import json, re, sys, subprocess, tempfile, shutil
from pathlib import Path
from pyslang.syntax import SyntaxTree
from pyslang import ast, Bag
b = Path(sys.argv[1]); m = json.loads((b/"oracle/rename_map.json").read_text())
case = json.loads((b/"case_renamed.json").read_text())
opts = ast.CompilationOptions(); opts.topModules = {case["top"]}
comp = ast.Compilation(Bag([opts])); comp.addSyntaxTree(SyntaxTree.fromFile(str(b/"design_renamed.sv")))
d = comp.getAllDiagnostics(); print(b.name, "slang errors", sum(x.isError() for x in d))
def mp(path):
    out=[]
    for part in path.split("."):
        mm = re.match(r"(\w+)(\[.*\])?$", part); out.append(m.get(mm.group(1), mm.group(1)) + (mm.group(2) or ""))
    return ".".join(out)
cfg = json.loads((b/"oracle/check.json").read_text())
cfg["top"] = m.get(cfg["top"], cfg["top"])
cfg["params"] = {m.get(k,k): v for k,v in cfg.get("params",{}).items()}
cfg["probes"] = {k: [mp(w), n] for k,(w,n) in cfg["probes"].items()}
cfg["escape"]["init"] = {mp(k): v for k,v in cfg["escape"]["init"].items()}
cfg["escape"]["hold"] = {m.get(k,k): v for k,v in cfg["escape"]["hold"].items()}
with tempfile.TemporaryDirectory() as t:
    tb = Path(t)/b.name; (tb/"oracle").mkdir(parents=True)
    shutil.copy(b/"design_renamed.sv", tb/"design.sv"); (tb/"oracle/check.json").write_text(json.dumps(cfg))
    r = subprocess.run([sys.executable, "tools/yosys_check.py", str(tb)], capture_output=True, text=True)
    print(b.name, "renamed formal check:", "as_expected" if '"as_expected": true' in r.stdout else r.stdout[-800:] + r.stderr[-800:])
