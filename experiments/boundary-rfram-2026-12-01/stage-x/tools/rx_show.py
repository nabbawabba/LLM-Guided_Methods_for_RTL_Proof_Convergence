#!/usr/bin/env python3
"""Read-only reader for Stage X cells (zero Jasper, zero model). Per cell it prints everything rv_show.py prints
(per round: consumer verdicts with Stage R's counterexample class, replays, proposed / admitted contracts, gate and
provider verdicts, progress; first round with no abstract counterexample; credit) and, per C round:
  - the divergence report of the round: verdict, first infeasible frame, blame and blamed outputs, allowed values,
    per-output horizons, number of probes (skipped ones), wall seconds of the call;
  - for every proposed, admitted and certified contract: the cut outputs it references and whether one of them is
    a blamed output (plus the loop's own recorded divergence_mentions for the certified ones).
The server part is stage-v/tools/rv_rounds.py (unchanged, its __main__ block disabled) followed by rx_rounds.py,
sent over ssh (`python3 -B -` on the host, nothing written there). Works on Stage V cells too (no report there).

Amendment X2: for long-diagnostic cells (ids rx-bc-<case>-<variant>-n<N>-<draw>, rx_long.py), or for any cell with
--convergence, it also prints per original: the first round whose consumer shows no abstract counterexample, the
contracts certified before that round (the ones that consumer assumes), the case-clock offset of the guard step that
returned that consumer (an upper bound: the step also runs the round's divergence call and request), and the final's
verdicts and credit.

  python3 -B rx_show.py rx-bc-add-r-1 [...] [--host eda-3] [--json] [--convergence]
"""
import json
import os
from pathlib import Path
import subprocess
import sys

TOOLS = Path(__file__).resolve().parent
STAGE = TOOLS.parent
RV_TOOLS = STAGE.parent / "stage-v" / "tools"
sys.path.insert(0, str(RV_TOOLS))
import rv_show  # noqa: E402

try:
    WS = os.environ.get("CIV_SITE_ROOT") or open(os.path.expanduser("~/.civ_site_root")).read().strip()
except OSError:
    WS = ""
if not WS.startswith("/"):
    raise SystemExit("set CIV_SITE_ROOT (or ~/.civ_site_root) to the absolute project root on the hosts")
AREAS = {"rx-": f"{WS}/artifacts/boundary-rfram-20261201/stage-x", "rv-": f"{WS}/artifacts/boundary-rfram-20261201/stage-v"}
LOCAL = {"rx-": STAGE, "rv-": STAGE.parent / "stage-v"}
GUARD = 'if __name__ == "__main__":\n    print(json.dumps([main(d) for d in sys.argv[1:]], indent=1, default=str))\n'


def server_script():
    base = (RV_TOOLS / "rv_rounds.py").read_text()
    if base.count(GUARD) != 1:
        raise SystemExit("rv_rounds.py changed: its __main__ block is not the expected one")
    return base.replace(GUARD, "") + "\n" + (TOOLS / "rx_rounds.py").read_text()


def server_rounds(cells, host):
    done = subprocess.run(["ssh", "-o", "BatchMode=yes", host, "python3", "-B", "-"]
                          + [f"{AREAS[c[:3]]}/cells/{c}" for c in cells],
                          input=server_script(), capture_output=True, text=True, timeout=600)
    if done.returncode:
        raise SystemExit(f"rx_rounds on {host} failed: {done.stderr[-800:]}")
    return json.loads(done.stdout)


def local(cell):
    path = LOCAL[cell[:3]] / "cells" / cell / "fresh.json"
    rec = json.loads(path.read_text()) if path.is_file() else {}
    return {"outcome": rec.get("outcome"), "credit": rec.get("credit"), "stage": rec.get("stage_x") or rec.get("stage_v"),
            "learning_outcome": (rec.get("learning") or {}).get("unattended_outcome"),
            "final": {k: (rec.get("final") or {}).get(k) for k in ("label", "dispatch_offset", "prove_limit_seconds",
                                                                    "end_offset")},
            "final_targets": (((rec.get("final") or {}).get("report") or {}) if isinstance(
                (rec.get("final") or {}).get("report"), dict) else {}).get("targets"),
            "clock": (rec.get("stage_i") or {}).get("clock"), "consumer_offsets": consumer_offsets(cell)}


def consumer_offsets(cell):
    """{consumer phase name: case-clock offset of the first guard step_end that lists it} (local guard file)."""
    path = LOCAL[cell[:3]] / "runs" / cell / "guard.jsonl"
    out = {}
    try:
        rows = [json.loads(x) for x in path.read_text().splitlines() if x.strip()]
    except (OSError, ValueError):
        return out
    for r in rows:
        if r.get("event") == "step_end" and r.get("t0") is not None:
            for c in r.get("consumers") or []:
                out.setdefault(Path(c).name, round(r["monotonic"] - r["t0"], 1))
    return out


def long_cell(cell):
    parts = cell.split("-")
    return len(parts) == 6 and parts[4][:1] == "n" and parts[4][1:].isdigit()


def show_convergence(row):
    conv, loc = row.get("convergence") or {}, row["local"]
    print(f"  -- convergence (C rounds used {conv.get('c_rounds_used')}, certified contracts {conv.get('certified_total')},"
          f" clock {loc.get('clock')})")
    hits = conv.get("targets") or {}
    print("  both originals free from: " + (f"round {max(hits['rd']['round'], hits['pc']['round'])}"
                                            if "rd" in hits and "pc" in hits else "never (within the rounds run)"))
    for t in ("rd", "pc"):
        hit = hits.get(t)
        if not hit:
            print(f"  {t}: an abstract counterexample in every consumer run (never free within the rounds run)")
        else:
            at = loc["consumer_offsets"].get(hit.get("consumer")) if hit.get("consumer") else None
            print(f"  {t}: first free at round {hit['round']} ({hit['via']} {hit.get('consumer')}), verdict "
                  f"{hit['verdict']}, case-clock offset <= {at} s; certified before it: {len(hit['certified_before'])}")
            for c in hit["certified_before"]:
                print(f"      r{c['round']} {c['name']} [{c.get('shape') or 'single_cycle'}]: {c.get('expression')}")
            if hit.get("assumed_by_consumer") is not None and sorted(hit["assumed_by_consumer"]) != sorted(
                    c["name"] for c in hit["certified_before"]):
                print(f"      note: that consumer records assumed {hit['assumed_by_consumer']}")
        fin = ((loc.get("final_targets") or {}).get(t) or {})
        parts = [(p.get("part"), p.get("verdict"), p.get("seconds_from_tool_start")) for p in fin.get("parts") or []]
        print(f"  {t}: final {loc['final'].get('label')} (dispatch {loc['final'].get('dispatch_offset')}, L "
              f"{loc['final'].get('prove_limit_seconds')}): proved={fin.get('proved')} parts={parts}; "
              f"credit {json.dumps((loc.get('credit') or {}).get(t))}")


def show_divergence(r):
    dv = r.get("divergence")
    if not dv:
        print("    divergence: none (setting off or not reached)")
        return
    print(f"    divergence {dv['phase']} usable={dv['usable']} verdict={dv['verdict']} "
          f"first_infeasible={dv['first_infeasible_frame']} blame={dv['blame']} blamed={dv['blamed_outputs']} "
          f"probes={dv['probes']} skipped={dv['skipped']} wall={dv['elapsed_seconds_including_queue']}")
    if dv.get("problems"):
        print(f"      problems {dv['problems']}")
    if dv.get("relevant_outputs") is not None:
        print(f"      headline {dv.get('headline')}  relevant={dv['relevant_outputs']} "
              f"(available={dv.get('relevance_available')}; {dv.get('relevance_phase')}, "
              f"{dv.get('relevance_seconds')} s)")
        print(f"      cannot influence the target in the cut design: {dv.get('out_of_cone_outputs')}; "
              f"referenced by assumed contracts: {dv.get('coupled_by_contracts')}")
    if dv.get("allowed_values"):
        print(f"      allowed_values {dv['allowed_values']}")
    if dv.get("horizons"):
        print(f"      horizons {dv['horizons']}")
    for c in r.get("contract_refs") or []:
        print(f"      {c['kind']:8s} {c['name']} certified={c['certified']} ports={c['ports']} "
              f"({c['ports_by']}) mentions_blamed={c['mentions_blamed']} mentions_relevant={c.get('mentions_relevant')}")
    if r.get("divergence_mentions_recorded") is not None:
        print(f"      loop divergence_mentions (certified) {r['divergence_mentions_recorded']}")
    if r.get("relevance_mentions_recorded") is not None:
        print(f"      loop relevance_mentions (certified) {r['relevance_mentions_recorded']}")


def main(argv):
    as_json = "--json" in argv
    convergence = "--convergence" in argv
    host = argv[argv.index("--host") + 1] if "--host" in argv else "eda-3"
    cells = [a for i, a in enumerate(argv) if a[:3] in AREAS and (i == 0 or argv[i - 1] != "--host")]
    if not cells:
        raise SystemExit(__doc__)
    rows = server_rounds(cells, host)
    out = [dict(srv, local=local(srv["cell"])) for srv in rows]
    if as_json:
        print(json.dumps(out, indent=1, default=str))
        return
    for row in out:
        print(f"== divergence setting: {row.get('divergence_setting')}  rx={row.get('rx')}")
        loc = dict(row["local"], stage_v=row["local"].get("stage"))
        rv_show.show(row, loc)
        print("  -- divergence per C round")
        for r in row.get("rounds", []):
            if r["kind"] == "C":
                print(f"  round {r['round']}")
                show_divergence(r)
        if convergence or long_cell(row["cell"]):
            show_convergence(row)


if __name__ == "__main__":
    main(sys.argv[1:])
