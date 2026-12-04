#!/usr/bin/env python3
"""Read-only reader for finished Stage U BC / M1R cells (zero Jasper, zero model): stage-o/tools/ro_show.py imported
UNCHANGED (and through it Stage I's ri_report.py / ri_show.py and the server ri_stamps.py), re-pointed in this process
at the Stage U areas (ro_show.STAGE, ri_report.STAGE -> stage-u; ri_report.AREA -> $FP/artifacts/boundary-rfram-
20261201/stage-u). FACTS.validity.wrapper / ri_local are read from the record's `stage_u` block (ro_show reads
`stage_o`, which Stage U cells do not have).
  python3 -B ru_show.py ru-bc-andi-1 [...]          (an existing stage-u/reports/<cell>.json is reused, not rewritten)
  python3 -B ru_show.py --json ru-bc-andi-1 [...]   (FACTS only, as JSON)"""
import json
from pathlib import Path
import sys

STAGE = Path(__file__).resolve().parent.parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(STAGE.parent / "stage-o" / "tools"))
import ro_show  # noqa: E402

ri_report, ri_show = ro_show.ri_report, ro_show.ri_show
ro_show.STAGE = ri_report.STAGE = STAGE
ri_report.AREA = f"{ri_report.WS}/artifacts/boundary-rfram-20261201/stage-u"
_facts = ro_show.facts


def facts(cell):
    if not cell.startswith("ru-"):
        raise SystemExit("ru_show reads Stage U cells (ru-*) only")
    f = _facts(cell)
    su = json.loads((STAGE / "cells" / cell / "fresh.json").read_text()).get("stage_u") or {}
    f["validity"].update(wrapper=(su.get("wrapper_sha256") or "")[:8], ri_local=(su.get("ri_local_sha256") or "")[:8])
    return f


if __name__ == "__main__":
    as_json = "--json" in sys.argv[1:]
    cells = [c for c in sys.argv[1:] if c != "--json"]
    if as_json:
        print(json.dumps([facts(c) for c in cells], indent=1, default=str))
    else:
        for c in cells:
            ri_show.show(c)
            print(" FACTS " + json.dumps(facts(c), indent=1, default=str))
