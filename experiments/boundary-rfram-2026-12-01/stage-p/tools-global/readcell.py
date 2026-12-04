#!/usr/bin/env python3
"""Read-only facts of a finished global cell (Stage I `ri-g-*` or Stage L `rl-g-*`) for the Stage L M2 arm and reports.

  python3 -B readcell.py --cell-dir <local roots/<case>/client/cells/<cell>> [--host eda-N] [--no-ssh]

Prints one JSON object:
  helpers    (a) every certified global helper the shared final assumed, in final order: candidate_id, batch
             (root|child), exact expression, helper_key, assume name (civ_gh_cert_<i>), certificate_sha256, the run id of
             its own 60 s direct proof (direct_run_id) and the server directory of that proof record
             (<server cell>/<root|child>/h-proof-<id>/, holding script.tcl, call.json, classification.json).
             Source: cell.json branches.<branch>.final.certificates (re-derived and re-verified by the stock final and
             its post-budget audit). Refuted / pending helpers are not in that list (listed separately with verdicts).
  F          (b) the shared-prefix end on the cell clock = branches.<branch>.final.dispatch_t (controller monotonic
             seconds since t0, t0 taken just before P0 dispatch); also pair.fork_t (decision time, a few ms earlier).
  credits    (c) per original: the flow's credit (first_defensible_t = end of the ssh call that returned the first
             validated proof; P0/retry/final) and, for a Stage L final with stamps, the determination time
             F + (verdict line seen - wrapper start), from <server area>/stamps/<cell>-final-<branch>.jsonl (±1 s).
Nothing is written anywhere.
"""
import argparse
import json
from pathlib import Path
import re
import shlex
import subprocess

TARGET_OF = {"testbench.checker_inst.o_rd_wdata_match": "rd", "testbench.checker_inst.o_pc_wdata_match": "pc"}
VERDICT = re.compile(r'(\d+)\.(\d+)\.(\S+): The property "([^"]+)" was (\w+) in ([0-9.]+) s')


def final_branch(rec):
    """The branch whose final ran (shared when no fork)."""
    for name in ("shared", "bh", "m2"):
        fin = ((rec.get("branches") or {}).get(name) or {}).get("final") or {}
        if fin.get("launched"):
            return name, fin
    return None, {}


def stamps_rows(host, server_cell, final_dir, no_ssh):
    path = f"{Path(server_cell).parent}/stamps/{Path(server_cell).name}-{final_dir}.jsonl"
    if no_ssh:
        return path, None
    p = subprocess.run(["ssh", "-o", "BatchMode=yes", host, f"cat {shlex.quote(path)} 2>/dev/null"],
                       capture_output=True, text=True)
    rows = [json.loads(x) for x in p.stdout.splitlines() if x.strip()]
    return path, rows or None


def determination(rows, F):
    start = next((r["t"] for r in rows if r.get("event") == "wrapper_start"), None)
    proof = next((r["t"] for r in rows if "IPF036" in r.get("line", "")), None)
    out = {}
    for r in rows:
        m = VERDICT.search(r.get("line", ""))
        if m and start is not None:
            t = TARGET_OF.get(m.group(4), m.group(4))
            out[t] = {"verdict": m.group(5), "engine": m.group(3), "engine_local_time": float(m.group(6)),
                      "elapsed_from_wrapper_start": r["t"] - start,
                      "elapsed_from_proof_start": None if proof is None else r["t"] - proof,
                      "case_clock_determined": F + (r["t"] - start)}
    shut = [r for r in rows if "IPF144" in r.get("line", "")]
    return out, {"wrapper_start": start, "proof_start_seen": proof,
                 "shutdown": [{"line": r["line"], "after_wrapper_start": r["t"] - start} for r in shut] if start else []}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--cell-dir", required=True, type=Path)
    p.add_argument("--host", default="eda-1")
    p.add_argument("--no-ssh", action="store_true")
    a = p.parse_args(argv)
    rec = json.loads((a.cell_dir / "cell.json").read_bytes())
    b2 = rec.get("b2") or {}
    root_ids = set((b2.get("batch1") or {}).get("candidates") or [])
    branch, fin = final_branch(rec)
    server_cell = rec["server_cell"]
    helpers = []
    for c in fin.get("certificates") or []:
        batch = "root" if c["candidate_id"] in root_ids else "child"
        helpers.append({"candidate_id": c["candidate_id"], "batch": batch, "expression": c["expression"],
                        "helper_key": c.get("helper_key"), "assume": c.get("assume"), "kind": c.get("kind"),
                        "certificate_sha256": c.get("certificate_sha256"), "direct_run_id": c.get("direct_run_id"),
                        "direct_record_dir": f"{server_cell}/{batch}/h-proof-{c['candidate_id']}"})
    screened = {}
    for batch in ("batch1", "child"):
        for cid, v in ((b2.get(batch) or {}).get("direct") or {}).items():
            screened[cid] = {"batch": "root" if batch == "batch1" else "child", "direct": v}
    not_certified = {cid: v for cid, v in screened.items() if cid not in {h["candidate_id"] for h in helpers}}
    F = fin.get("dispatch_t")
    credits = {arm: dict(v.get("credited") or {}) for arm, v in ((rec.get("pair") or {}).get("arms") or {}).items()}
    obs = {o["target"]: o for o in ((rec.get("branches") or {}).get(branch) or {}).get("observations") or []}
    final_view = {t: {"outcome": o.get("outcome"), "call_end_t": o.get("completed_t"), "engine_local": o.get("native_time"),
                      "validated": o.get("validated")} for t, o in obs.items()}
    out = {"cell": rec.get("cell"), "case": rec.get("case"), "server_cell": server_cell, "final_branch": branch,
           "F": F, "fork_t": (rec.get("pair") or {}).get("fork_t"), "final_limit": fin.get("prove_limit_seconds"),
           "final_end_t": fin.get("end_t"), "helpers": helpers, "screened_not_certified": not_certified,
           "credits_flow_call_end": credits, "final_observations": final_view, "targets": {
               t: {k: r.get(k) for k in ("outcome", "stage", "first_defensible_t", "credited")}
               for t, r in (rec.get("targets") or {}).items()}}
    if branch and F is not None:
        path, rows = stamps_rows(a.host, server_cell, f"final-{branch}", a.no_ssh)
        out["stamps_file"] = path
        if rows:
            det, meta = determination(rows, F)
            out["final_determination"], out["stamps_meta"] = det, meta
        else:
            out["final_determination"] = None
    print(json.dumps(out, indent=1, sort_keys=True, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
