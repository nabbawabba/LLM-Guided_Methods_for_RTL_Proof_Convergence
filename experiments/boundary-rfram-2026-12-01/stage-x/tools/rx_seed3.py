#!/usr/bin/env python3
"""Seeded cells (variant rcasfs) for the three cases that never had an rf_ram_if cell: andi, sb, slt. A process-local
wrapper that imports rx_seed.py UNCHANGED (sha256 pinned below: the bytes the running seeded cells use), which wraps
rx_scope_f / rx_scope / rx_local / ri_local unchanged. Relative to an rx_seed cell it changes exactly:

  1. case table: ri_local.DRIVER gains andi -> rd, sb -> pc, slt -> rd, taken from Stage U
     (stage-u/tools/ru_local.py NEW, the rf_ram cells of these cases; ru_local holds no other per-case setting: the
     launcher derives case_id serv_insn_<case>, and the pinned worktree 2081ff8's serv_hierarchy manifest holds the
     three cases). The six existing entries are checked unchanged first;
  2. `run` and the default preflight cells: only andi, sb, slt (the six existing cases go through rx_seed.py);
  3. the record also gets a `stage_xseed3` block (this wrapper / rx_seed sha256, the added case table and its source).
Everything else is rx_seed's: pin 2081ff8, client-xg, rcasf flags + --seed-contracts, final tools-seed/lfs_seed.py,
N 1..4 (registered 4), clock 1800 / 1300 / 1800 / 25, BC and M1R, leave-one-out, ids rx-<bc|m1r>-<case>-rcasfs-<src>-<d>.

  python3 -B rx_seed3.py plan-check --seed-from rx-bc-bge-rcasf-n10-1 --max-c-rounds 4
  python3 -B rx_seed3.py preflight --host eda-X --seed-from rx-bc-bge-rcasf-n10-1 --max-c-rounds 4 \
                                   [--cell rx-bc-andi-rcasfs-bge-1 ...]
  python3 -B rx_seed3.py run --label BC|M1R --case andi|sb|slt --host eda-X --seed-from rx-bc-bge-rcasf-n10-1 \
                             --max-c-rounds 4 [--draw 2]
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys

TOOLS = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(TOOLS))
import rx_seed as sd  # noqa: E402

ri, rx = sd.ri, sd.rx
RX_SEED_SHA = "f88ff1be631dd23c18df5606dfe8e4d520a61cc70665e3114b08ebe856615d00"   # as the running seeded cells use it
EXISTING = {"add": "rd", "xori": "rd", "srai": "rd", "bge": "pc", "jalr": "pc", "sw": "pc"}
NEW = {"andi": "rd", "sb": "pc", "slt": "rd"}                     # stage-u/tools/ru_local.py NEW
NEW_SOURCE = "boundary-rfram-2026-12-01/stage-u/tools/ru_local.py (NEW: andi rd, sb pc, slt rd)"
SEED_DRIVER = sd.Driver


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest() if Path(path).is_file() else None


class Driver(SEED_DRIVER):
    def __init__(self, a, lc, label, width, driver):
        super().__init__(a, lc, label, width, driver)
        self.record["stage_xseed3"] = {"wrapper_sha256": sha(__file__), "rx_seed_sha256": sha(sd.__file__),
                                       "case_table_added": dict(NEW), "case_table_source": NEW_SOURCE}


def widen():
    """Stage U's widening of ri_local.DRIVER, verbatim in effect: the six existing entries must be the frozen ones."""
    if {k: ri.DRIVER.get(k) for k in EXISTING} != EXISTING or set(ri.DRIVER) - set(EXISTING) - set(NEW):
        raise SystemExit("ri_local.DRIVER's existing entries are not the frozen ones")
    for k, v in NEW.items():
        if ri.DRIVER.get(k, v) != v:
            raise SystemExit(f"ri_local.DRIVER already maps {k} to {ri.DRIVER[k]!r}")
        ri.DRIVER[k] = v


def bind(n, source):
    if sha(sd.__file__) != RX_SEED_SHA:
        raise SystemExit("rx_seed.py differs from the bytes this wrapper was checked against")
    widen()
    sd.Driver = Driver           # rx_seed.bind installs rx_seed.Driver (read at call time)
    sd.bind(n, source)           # also removes the source case from ri.DRIVER (leave-one-out)


def plan_check():
    """rx_seed's plan-check over all eight leave-one-out cases (16 cells); its fixed ten-cell ids check is replaced."""
    out = sd.plan_check()
    out["problems"] = [p for p in out["problems"] if p != "stage_xseed: ids"]
    want = sorted(sd.cell_id(l, c) for c in ri.DRIVER for l in ri.LABELS)
    x3 = {"rx_seed_unchanged": sha(sd.__file__) == RX_SEED_SHA,
          "case_table": ri.DRIVER == {k: v for k, v in dict(EXISTING, **NEW).items() if k != sd.STATE["source_case"]},
          "ids": sorted(out["cells"]) == want and len(want) == 16,
          "new_cells": all(sd.cell_id(l, c) in out["cells"] for c in NEW for l in ri.LABELS)}
    out["stage_xseed"]["ids"] = x3["ids"]
    out["stage_xseed3"] = dict(x3, case_table_added=dict(NEW), source=NEW_SOURCE)
    out["problems"] += [f"stage_xseed3: {k}" for k, ok in x3.items() if not ok]
    out["ok"] = not out["problems"] and out["peer_present"] and not out["missing_tools"] and all(
        v is not False for v in out["stage_x"].values())
    return out


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)

    def common(sp):
        sp.add_argument("--max-c-rounds", type=int, required=True, help="loop contract-round limit, 1..4 (registered 4)")
        sp.add_argument("--seed-from", required=True, help="a completed Stage X cell of another case")
    common(sub.add_parser("plan-check"))
    f = sub.add_parser("preflight")
    f.add_argument("--host", required=True)
    f.add_argument("--cell", action="append")
    common(f)
    r = sub.add_parser("run")
    r.add_argument("--label", required=True, choices=ri.LABELS)
    r.add_argument("--case", required=True, choices=sorted(NEW))
    r.add_argument("--host", required=True)
    r.add_argument("--draw", type=int, default=1, choices=(1, 2), help="2 only for a technical repeat")
    common(r)
    a = p.parse_args(argv)
    bind(a.max_c_rounds, a.seed_from)
    if a.cmd == "run":
        if sha(sd.rs.__file__) != sd.xf.RX_SCOPE_SHA or sha(rx.__file__) != sd.rs.RX_LOCAL_SHA:
            raise SystemExit("rx_scope.py / rx_local.py differ from the bytes this wrapper was checked against")
        out = rx.run(a.label, a.case, a.host, a.draw)
    elif a.cmd == "plan-check":
        out = plan_check()
    else:
        new = [c for c in ri.ALL_CELLS if c.split("-")[2] in NEW]
        cells = a.cell or new
        known = set(new) | {c[:-1] + "2" for c in new}
        if set(cells) - known:
            raise SystemExit(f"unknown cells for this wrapper (andi, sb, slt only): {sorted(set(cells) - known)}")
        out = sd.preflight(a.host, cells)
    print(json.dumps(out, indent=1, sort_keys=True, default=str))
    if a.cmd in ("plan-check", "preflight"):
        return 0 if out["ok"] else 1
    return 3 if out.get("refused") else 0


if __name__ == "__main__":
    raise SystemExit(main())
