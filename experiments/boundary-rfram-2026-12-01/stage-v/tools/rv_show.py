#!/usr/bin/env python3
"""Read-only reader for Stage V cells (zero Jasper, zero model). Per cell it prints:
  - per loop round: kind (C / H), the consumer's verdicts, each abstract counterexample's class (first divergence of
    the free rf_ram_if outputs against Stage R's interface+RAM model: L-RDY, L-X0, L-SHIFT, L-STAB, L-RAW; laws in
    order of first cycle), the replay verdicts, the proposed and admitted contracts (shape + text), gate and
    provider verdicts, the retry targets;
  - the first round whose consumer had no abstract counterexample in either original ("never" if none);
  - credit per original (from the local fresh.json, the launcher's credit rule) and the M1 helper batches.
The server part is rv_rounds.py, sent over ssh (`python3 -B -` on the host, nothing written there).

  python3 -B rv_show.py rv-bc-add-1 [...] [--host eda-3] [--json]
"""
import json
import os
from pathlib import Path
import subprocess
import sys

TOOLS = Path(__file__).resolve().parent
STAGE = TOOLS.parent
try:
    WS = os.environ.get("CIV_SITE_ROOT") or open(os.path.expanduser("~/.civ_site_root")).read().strip()
except OSError:
    WS = ""
if not WS.startswith("/"):
    raise SystemExit("set CIV_SITE_ROOT (or ~/.civ_site_root) to the absolute project root on the hosts")
AREA = f"{WS}/artifacts/boundary-rfram-20261201/stage-v"


def server_rounds(cells, host):
    done = subprocess.run(["ssh", "-o", "BatchMode=yes", host, "python3", "-B", "-"]
                          + [f"{AREA}/cells/{c}" for c in cells],
                          input=(TOOLS / "rv_rounds.py").read_text(), capture_output=True, text=True, timeout=600)
    if done.returncode:
        raise SystemExit(f"rv_rounds.py on {host} failed: {done.stderr[-800:]}")
    return json.loads(done.stdout)


def local(cell):
    path = STAGE / "cells" / cell / "fresh.json"
    rec = json.loads(path.read_text()) if path.is_file() else {}
    return {"outcome": rec.get("outcome"), "credit": rec.get("credit"), "stage_v": rec.get("stage_v"),
            "learning_outcome": (rec.get("learning") or {}).get("unattended_outcome"),
            "final": {k: (rec.get("final") or {}).get(k) for k in ("label", "dispatch_offset", "prove_limit_seconds",
                                                                    "end_offset")}}


def cex_text(row):
    cex = row.get("cex") or {}
    if not cex:
        return ""
    used = cex.get("first_used")
    return (f" class={cex.get('class')}@{cex.get('first_cycle')} laws={cex.get('law_order')}"
            + (f" first_used={used[1]['law']}@{used[0]}" if used else ""))


def show(srv, loc):
    print(f"== {srv['cell']}  boundary={srv.get('boundary')}  policy={srv.get('policy')}  m1={bool(srv.get('m1'))}")
    print(f"   learning={loc.get('learning_outcome')}  outcome={loc.get('outcome')}  final={loc.get('final')}")
    for r in srv.get("rounds", []):
        print(f"  round {r['round']} [{r['kind']}] outcome={r.get('outcome')}")
        con = r.get("consumer") or {}
        for t, row in sorted((con.get("targets") or {}).items()):
            print(f"    consumer {con.get('phase')} {t}: {row.get('verdict')} ({row.get('status')}, "
                  f"len {row.get('trace_length')}){cex_text(row)}")
        if r.get("replays"):
            print(f"    replays {r['replays']}")
        if r["kind"] == "C":
            print(f"    response {r.get('status')}; proposed {len(r.get('proposed') or [])}")
            for c in r.get("admitted") or []:
                name = c.get("name")
                print(f"    C {name} [{c.get('shape') or 'single_cycle'}] gate={(r.get('gate') or {}).get(name)} "
                      f"provider={((r.get('provider') or {}).get(name) or {}).get('verdict')}: {c.get('expression')}")
            for c in r.get("proposed") or []:
                if c.get("expression") not in {a.get("expression") for a in r.get("admitted") or []}:
                    print(f"    not admitted {c.get('id')}: {c.get('expression')}")
            if r.get("not_imported"):
                print(f"    not_imported {r['not_imported']}")
            print(f"    progress {r.get('progress')}")
        if r.get("helper"):
            print(f"    H {r['helper']}")
    free = srv.get("no_abstract_cex_from")
    # round k's consumer is the retry consumer of round k-1 (it assumes every contract certified before round k)
    print("  first consumer with no abstract counterexample in either original: "
          + (f"round {free['round']} ({free['consumer']}); C rounds before it: "
             f"{sum(1 for r in srv.get('rounds', [])[:free['round'] - 1] if r['kind'] == 'C')}"
             if free else "never (within the rounds run)"))
    print(f"  C rounds used: {srv.get('c_rounds_used')}  credit: {json.dumps(loc.get('credit'))}")


def main(argv):
    as_json = "--json" in argv
    host = argv[argv.index("--host") + 1] if "--host" in argv else "eda-3"
    cells = [a for i, a in enumerate(argv) if a.startswith("rv-") and (i == 0 or argv[i - 1] != "--host")]
    if not cells:
        raise SystemExit(__doc__)
    rows = server_rounds(cells, host)
    out = [dict(srv, local=local(srv["cell"])) for srv in rows]
    if as_json:
        print(json.dumps(out, indent=1, default=str))
    else:
        for row in out:
            show(row, row["local"])


if __name__ == "__main__":
    main(sys.argv[1:])
