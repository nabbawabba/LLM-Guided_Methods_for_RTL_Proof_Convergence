#!/usr/bin/env python3
"""Stage AB script builder (no model call).

  abbuild.py CASE CELL
Source  = Stage R4 (ii) script  $A/stage-r/r4/CASE-ii/script.tcl (read only).
Learned = every `assume -name civ_hc_* {...}` line of the cell's stored final cut script
          $A/stage-x/finals/CELL-cut-*/cut/script.tcl (read only), byte for byte, in its order.
Edit    = the four consecutive reference lines `assume -name r_C1x|r_C2a|r_C2b|r_C3 {...}` are replaced by the
          learned lines. Nothing else changes; the check below refuses otherwise.
Checks  = (1) exactly one final cut script; (2) learned names == union of names in the cell's
          loop/contracts/round-*-admitted.json; (3) unified diff touches only the four reference lines (removed)
          and the learned lines (added); (4) after the edit no r_C* assume remains.
Output  = $A/stage-ab/CASE/{script.tcl, script.diff, plan.json}; refuses if the directory exists.
"""
import difflib, glob, hashlib, json, os, re, sys
from pathlib import Path

A = Path(os.environ["FP"]) / "artifacts/boundary-rfram-20261201"
case, cell = sys.argv[1:3]
sha = lambda b: hashlib.sha256(b.encode()).hexdigest()

src = A / "stage-r/r4" / f"{case}-ii" / "script.tcl"
old = src.read_text()
finals = glob.glob(str(A / "stage-x/finals" / f"{cell}-cut-*" / "cut" / "script.tcl"))
if len(finals) != 1:
    raise SystemExit(f"refused: {len(finals)} final cut scripts")
fin = Path(finals[0]).read_text()
learned = [l + "\n" for l in fin.splitlines() if re.match(r"^assume -name civ_hc_\S+ \{.*\}$", l)]
names = [l.split()[2] for l in learned]
admitted = []
for f in sorted(glob.glob(str(A / "stage-x/cells" / cell / "loop/contracts/round-*-admitted.json"))):
    admitted += [c["name"] for c in json.load(open(f))["contracts"]]
if sorted("civ_hc_" + n for n in admitted) != sorted(names):
    raise SystemExit(f"refused: final-script names {names} != admitted {admitted}")

ref = re.findall(r"^assume -name r_C(?:1x|2a|2b|3) \{[^\n]*\}\n", old, re.M)
if len(ref) != 4:
    raise SystemExit("refused: reference lines")
block = "".join(ref)
if old.count(block) != 1:
    raise SystemExit("refused: reference block not consecutive/unique")
new = old.replace(block, "".join(learned))
if re.search(r"^assume -name r_C", new, re.M):
    raise SystemExit("refused: reference assume left")

diff = list(difflib.unified_diff(old.splitlines(True), new.splitlines(True), str(src), f"stage-ab/{case}/script.tcl", n=0))
minus = [l[1:] for l in diff if l.startswith("-") and not l.startswith("---")]
plus = [l[1:] for l in diff if l.startswith("+") and not l.startswith("+++")]
if minus != ref or plus != learned:
    raise SystemExit("refused: diff touches more than the contract assume lines")

d = A / "stage-ab" / case
d.mkdir(parents=True, exist_ok=False)
(d / "script.tcl").write_text(new)
(d / "script.diff").write_text("".join(diff))
(d / "plan.json").write_text(json.dumps({
    "case": case, "cell": cell, "source_script": str(src), "source_sha256": sha(old),
    "final_cut_script": finals[0], "final_cut_script_sha256": sha(fin),
    "reference_removed": [l.split()[2] for l in ref], "learned": names, "n_learned": len(names),
    "learned_lines_sha256": sha("".join(learned)), "script_sha256": sha(new),
    "limit_s": 1800, "runner": {"jobs": 8, "watchdog": 1920, "queue_timeout": 600},
    "tool_sha256": sha(Path(__file__).read_text())}, indent=1) + "\n")
print(d, len(names), "learned;", len(minus), "removed,", len(plus), "added")
