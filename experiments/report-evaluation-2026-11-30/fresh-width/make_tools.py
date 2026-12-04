#!/usr/bin/env python3
"""Generate tools/fixed_retry.py: the staged global-final verifier with ONE explicit width knob (zero Jasper).

  python3 -B make_tools.py            # writes tools/fixed_retry.py (refuses to overwrite a different file)
  python3 -B make_tools.py --check    # only verifies that tools/fixed_retry.py is the generated text

Source: matched-serv-2026-11-29/review/fixed_retry.py, the file every BH/M2 controller registers as fixed_retry.py
(fresh_bh.TOOLS, inherited by fresh_m2 -> role_pair -> b2_cell -> mg_cell -> mg_cell_qb -> tx_global). It hard-codes
jobs 2 in two places: Diagnostic.launch (runner.run jobs=cti.BUDGET["engine_jobs"], asserted 2 in imports) and
Diagnostic.verify (manifest engine_jobs != 2). The edits below add module constants FINAL_JOBS = 2 and
WIDTH_READBACK = False and use them there; with these defaults the tool behaves exactly as the original (the same
runner call, the same checks, the same report values). Only the bgfw<W>.py wrappers change them, per process, for
the final solve. Learning tools that import fixed_retry (longc/longh, via lcgw.py) leave the defaults untouched.
"""
import argparse
import hashlib
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
SOURCE = PROJECT / "matched-serv-2026-11-29" / "review" / "fixed_retry.py"
TARGET = HERE / "tools" / "fixed_retry.py"

KNOBS = ('ORIGINAL_SECONDS, SECONDS = 60, 300\n'
         '# fresh-width lane (report-evaluation-2026-11-30/fresh-width): the final solve\'s engine jobs and the runner\'s\n'
         '# opt-in width readback. These defaults reproduce the original tool; only bgfw<W>.py changes them.\n'
         'FINAL_JOBS, WIDTH_READBACK = 2, False\n')
EDITS = [
    ("ORIGINAL_SECONDS, SECONDS = 60, 300\n", KNOBS),
    ('"watchdog_seconds": args.watchdog, "engine_jobs": 2, "original_cell": str(self.cell),',
     '"watchdog_seconds": args.watchdog, "engine_jobs": FINAL_JOBS, "original_cell": str(self.cell),'),
    ('                            jobs=cti.BUDGET["engine_jobs"], workspace_root=str(self.ws),\n'
     '                            queue_timeout=native.QUEUE_TIMEOUT_SECONDS)\n',
     '                            jobs=FINAL_JOBS, workspace_root=str(self.ws),\n'
     '                            queue_timeout=native.QUEUE_TIMEOUT_SECONDS,\n'
     '                            **({"width_readback": True} if WIDTH_READBACK else {}))\n'),
    ('or manifest.get("engine_jobs") != 2\n', 'or manifest.get("engine_jobs") != FINAL_JOBS\n'),
    ('            problems.append("run manifest is not bound to this script, label, jobs 2 and watchdog")\n'
     '        events = result.get("events") or []\n',
     '            problems.append(f"run manifest is not bound to this script, label, jobs {FINAL_JOBS} and watchdog")\n'
     '        if WIDTH_READBACK:      # fresh-width lane: launch.tcl, Jasper readback and jg.log agree with FINAL_JOBS\n'
     '            import fwwidth\n'
     '            self.report["width"] = fwwidth.evidence(str(manifest.get("run_dir", "")), FINAL_JOBS)\n'
     '            problems += self.report["width"]["problems"]\n'
     '        events = result.get("events") or []\n'),
]


def generate(text):
    for old, new in EDITS:
        if text.count(old) != 1:
            raise SystemExit(f"anchor not found exactly once in fixed_retry.py: {old[:80]!r}")
        text = text.replace(old, new)
    return text


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--check", action="store_true")
    a = p.parse_args(argv)
    original = SOURCE.read_text()
    out = generate(original)
    print(f"source {SOURCE} sha256 {hashlib.sha256(original.encode()).hexdigest()}")
    if a.check or TARGET.exists():
        if not TARGET.exists() or TARGET.read_text() != out:
            raise SystemExit(f"{TARGET} is not the text generated from {SOURCE}")
        print(f"{TARGET} matches; sha256 {hashlib.sha256(out.encode()).hexdigest()}")
        return 0
    TARGET.write_text(out)
    print(f"wrote {TARGET}; sha256 {hashlib.sha256(out.encode()).hexdigest()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
