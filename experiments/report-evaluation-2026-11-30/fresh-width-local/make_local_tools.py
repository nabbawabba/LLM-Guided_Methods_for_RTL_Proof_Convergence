#!/usr/bin/env python3
"""Generate tools/lfs_w2.py and tools/lfs_w8.py: the stock LOCAL connected-final tool with a fixed final width
(zero Jasper; the fresh-width README "minimal follow-up", step 1).

  python3 -B make_local_tools.py            # writes both (refuses to overwrite a different text)
  python3 -B make_local_tools.py --check    # only verifies that both files are the generated text

Source: serv-proof-pilot-2026-11-29/local/final_solve.py, the file fresh_local.Driver requires every staged local final
to equal (fresh_local.LOCAL_FINAL). It hard-codes 2 engine jobs in the runner call and in classify's manifest check.
The edits (each anchor must occur exactly once) only:
  * add FINAL_JOBS = W, WIDTH_READBACK = True;
  * run the one native final with jobs=FINAL_JOBS and the feature-pin runner's width_readback=True;
  * require manifest engine_jobs == FINAL_JOBS, and launch.tcl / Jasper readback / jg.log to agree (fresh-width
    tools/fwwidth.py, staged beside the tool);
  * record final_jobs / width_readback / width evidence in the report.
Re-derivation of C and H (collect), the script (derive_script), the classification rules, the one-call rule and the
exclusive output are the stock code, byte for byte. Both arms use readback, so they differ only in W.
"""
import argparse
import hashlib
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
SOURCE = PROJECT / "serv-proof-pilot-2026-11-29" / "local" / "final_solve.py"
WIDTHS = (2, 8)


def edits(width):
    return [
        ('OUT_AREA = "artifacts/serv-proof-pilot-20261129/local"\n',
         'OUT_AREA = "artifacts/serv-proof-pilot-20261129/local"\n'
         '# fresh-width-local (report-evaluation-2026-11-30/fresh-width-local): this generated copy\'s fixed final width;\n'
         '# fwwidth.py (fresh-width tools) must be staged beside it.\n'
         f'FINAL_JOBS, WIDTH_READBACK = {width}, True\n'),
        ('            or manifest.get("engine_jobs") != 2 or float(manifest.get("watchdog_seconds", -1)) != float(watchdog)):\n'
         '        problems.append("run manifest is not bound to this script, label, jobs 2 and watchdog")\n',
         '            or manifest.get("engine_jobs") != FINAL_JOBS or float(manifest.get("watchdog_seconds", -1)) != float(watchdog)):\n'
         '        problems.append(f"run manifest is not bound to this script, label, jobs {FINAL_JOBS} and watchdog")\n'),
        ('              "seconds": a.seconds, "watchdog_seconds": watchdog, "original_cell": str(cell),\n',
         '              "seconds": a.seconds, "watchdog_seconds": watchdog, "original_cell": str(cell),\n'
         '              "final_jobs": FINAL_JOBS, "width_readback": WIDTH_READBACK,\n'),
        ('            result = d.runner.run(stage / "script.tcl", label, timeout=watchdog, jobs=2,\n'
         '                                  workspace_root=str(ws), queue_timeout=d.native.QUEUE_TIMEOUT_SECONDS)\n',
         '            result = d.runner.run(stage / "script.tcl", label, timeout=watchdog, jobs=FINAL_JOBS,\n'
         '                                  workspace_root=str(ws), queue_timeout=d.native.QUEUE_TIMEOUT_SECONDS,\n'
         '                                  width_readback=WIDTH_READBACK)\n'),
        ('            report["native"]["problems"] = problems\n',
         '            import fwwidth        # fresh-width-local: launch.tcl, Jasper readback and jg.log agree with FINAL_JOBS\n'
         '            report["width"] = fwwidth.evidence(result["run_dir"], FINAL_JOBS, require_readback=WIDTH_READBACK)\n'
         '            problems += report["width"]["problems"]\n'
         '            report["native"]["problems"] = problems\n'),
    ]


def generate(text, width):
    for old, new in edits(width):
        if text.count(old) != 1:
            raise SystemExit(f"anchor not found exactly once in {SOURCE.name}: {old[:80]!r}")
        text = text.replace(old, new)
    return text


def target(width):
    return HERE / "tools" / f"lfs_w{width}.py"


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--check", action="store_true")
    a = p.parse_args(argv)
    original = SOURCE.read_text()
    print(f"source {SOURCE} sha256 {hashlib.sha256(original.encode()).hexdigest()}")
    for width in WIDTHS:
        out, path = generate(original, width), target(width)
        if a.check or path.exists():
            if not path.exists() or path.read_text() != out:
                raise SystemExit(f"{path} is not the text generated from {SOURCE}")
            print(f"{path.name} matches; sha256 {hashlib.sha256(out.encode()).hexdigest()}")
            continue
        path.parent.mkdir(exist_ok=True)
        path.write_text(out)
        print(f"wrote {path.name}; sha256 {hashlib.sha256(out.encode()).hexdigest()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
