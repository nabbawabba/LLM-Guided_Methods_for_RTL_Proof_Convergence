#!/usr/bin/env python3
"""Stage L M2 attribution (zero Jasper, read only): lfi_attrib.py (staged beside; learning and the one cut final at
--jobs) plus the checks of the M2 cut final with imported helpers:
  * script identity: the final run's manifest script hashes to the bytes on disk and to the tool's recorded sha;
  * roster: the run's own `h_assumes` readback equals 5E + the certified contracts + the imported helpers that the
    final's result.json lists (each imported helper also emitted `h_imported_helper`);
  * stopat: the run's `h_cut after` stopats are exactly the boundary output (wrapper.uut.rf_ram.o_rdata);
  * imports: result.json re-verified them against their proof records and carries --offset F equal to --offset here.
  python3 -B rl_attrib.py --ws WS --cell WS/<area>/cells/<cell> --finals WS/<area>/finals --jobs 8 --offset F
Exit 0 attributed, 1 not.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import lfi_attrib  # noqa: E402

E5 = ["<embedded>::testbench._assume_0", "<embedded>::testbench.wrapper._assume_0",
      "<embedded>::testbench.wrapper._assume_0_1", "<embedded>::testbench.wrapper._assume_0_2",
      "<embedded>::testbench.wrapper._assume_0_3"]
BOUNDARY_OUTPUTS = {"wrapper.uut.rf_ram.o_rdata"}


def final_checks(finals_root, cell, offset):
    problems = []
    dirs = sorted(Path(finals_root).glob(f"{Path(cell).name}-cut-*s"))
    if len(dirs) != 1:
        return {"problems": [f"{len(dirs)} cut-final directories (need 1)"]}
    d = dirs[0]
    rep = json.loads((d / "result.json").read_text())
    cut = (rep.get("parts") or {}).get("cut") or {}
    call = cut.get("call") or {}
    run = Path(call.get("run_dir", ""))
    manifest = json.loads((run / "manifest.json").read_text())
    events = [json.loads(l) for l in (run / "events.jsonl").read_text().splitlines() if l.strip()]
    script = Path(manifest["script"])
    if script.resolve() != (d / "cut" / "script.tcl").resolve():
        problems.append("the final run's script is not this final's cut/script.tcl")
    digest = hashlib.sha256(script.read_bytes()).hexdigest()
    if not (digest == manifest.get("script_sha256") == call.get("script_sha256")):
        problems.append("script identity: bytes, manifest and recorded sha differ")
    assumed = cut.get("assumed") or {}
    imported = assumed.get("imported_helpers") or []
    expected = sorted(E5 + [f"<embedded>::{n}" for n in (assumed.get("contracts") or [])
                            + (assumed.get("local_helpers") or []) + imported])
    rosters = [e for e in events if e.get("event") == "h_assumes"]
    if len(rosters) != 1 or sorted(str(rosters[0].get("assumes", "")).split()) != expected:
        problems.append("roster: the native assume readback is not 5E + certified C + imported H")
    emitted = sorted(e.get("name") for e in events if e.get("event") == "h_imported_helper")
    if emitted != sorted(imported):
        problems.append(f"imported helper readback {emitted} != {sorted(imported)}")
    after = [e for e in events if e.get("event") == "h_cut" and e.get("phase") == "after"]
    stops = set(str(after[0].get("stopats", "")).split()) if len(after) == 1 else None
    if stops is None or {re.sub(r"\[.*\]$", "", s) for s in stops} != BOUNDARY_OUTPUTS \
            or after[0].get("env_stopats"):
        problems.append(f"stopat: {stops} is not exactly the boundary output")
    imp = rep.get("imports") or {}
    if imp.get("offset_seconds") is None or offset is None or abs(float(imp["offset_seconds"]) - offset) > 1e-6:
        problems.append(f"offset: final recorded {imp.get('offset_seconds')}, audit {offset}")
    if (imp.get("verified") or {}).get("refused"):
        problems.append(f"imports refused: {imp['verified']['refused']}")
    if rep.get("status") != "completed":
        problems.append(f"final tool status {rep.get('status')}")
    return {"final_dir": str(d), "run_id": call.get("run_id"), "imported": imported,
            "contracts": assumed.get("contracts"), "stopats": sorted(stops or []), "problems": problems}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--ws", required=True)
    p.add_argument("--cell", required=True)
    p.add_argument("--finals", required=True)
    p.add_argument("--jobs", type=int, required=True, choices=(2, 4, 8))
    p.add_argument("--offset", type=float, required=True)
    a = p.parse_args(argv)
    learning, finals, problems = lfi_attrib.rows_for(Path(a.ws) / "artifacts" / "runs", a.cell, a.finals)
    out = lfi_attrib.attribute(learning, finals, a.jobs, a.jobs, problems)
    try:
        out["m2_final"] = final_checks(a.finals, a.cell, a.offset)
    except (OSError, ValueError, KeyError) as exc:
        out["m2_final"] = {"problems": [f"unreadable: {type(exc).__name__}: {exc}"]}
    out["problems"] += out["m2_final"]["problems"]
    out["attributed"] = not out["problems"]
    print(json.dumps(out, indent=1, sort_keys=True, default=str))
    return 0 if out["attributed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
