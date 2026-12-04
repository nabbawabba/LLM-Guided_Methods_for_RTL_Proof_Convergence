#!/usr/bin/env python3
"""Stage AQ flow identity check (server side; no model, no Jasper, writes only its own output file).

For every stored global helper run of the bd91ea3 cells (Stage AG / AJ / AK: <cell>/{root,child,batch<n>} with a
request-bundle.json), the Stage AQ code (this worktree's serv_global + serv_helper_request) re-derives, read-only:

  1. the bundle from the run's own retained P0 / parent retry and SST (serv_global.checked / predecessor / sst_state /
     bundle_of); it must equal the stored request-bundle.json byte for byte;
  2. the request from that bundle (serv_helper_request.rebuild); it must equal the stored request the cell sent to
     the model (<cell>/request.json, child-request.json, batch<n>-request.json) byte for byte;
  3. with the run's flow record given `anomaly_listing: every_anomaly` IN MEMORY ONLY: the bundle gains exactly that
     one key, and the request has candidate cap 4 and ends in the anomaly-listing addendum.

Two patches, in this process only: serv_global.code_identity is replaced by a value equal to any record, because the
code differs from the one each stored run was initialized with (bd91ea3); and serv_hierarchy_native.EMPTY_INIT points
at the bd91ea3 worktree's empty.init (the same empty file; the gate script names the worktree's absolute path, so
without it every stored gate differs by that path alone). Every other check runs as in the flow (job and guard pins,
parent re-derivation, native re-reads, verified certificates, gate re-derivation through the stored requests). Nothing is written under the stored runs (re-derivation is read-only; the memo is in-process).

  cd $FP/worktrees/rfram-stageaq-<sha> && PYTHONPATH=.:src python3 -B $AQ/tools/aq_identity.py [--out FILE]
"""
import json
import os
import sys
from pathlib import Path

try:
    SITE_ROOT = os.environ.get("CIV_SITE_ROOT") or open(os.path.expanduser("~/.civ_site_root")).read().strip()
except OSError:
    SITE_ROOT = ""
if not SITE_ROOT.startswith("/"):
    raise SystemExit("set CIV_SITE_ROOT (or ~/.civ_site_root) to the absolute project root on the hosts")
FP = Path(SITE_ROOT)
AREA = FP / "artifacts/boundary-rfram-20261201"
STAGES = ("stage-ag", "stage-aj", "stage-ak")
STORED_WT = FP / "worktrees/rfram-stageag-bd91ea3"
REQUEST = {"root": "request.json", "child": "child-request.json"}


class AnyCode:
    def __eq__(self, other):
        return True

    def __ne__(self, other):
        return False


def runs():
    for st in STAGES:
        for cell in sorted((AREA / st / "global").glob("*/*-g-*")):
            for d in [cell / "root", cell / "child"] + sorted(cell.glob("batch[2-6]")):
                if (d / "request-bundle.json").is_file():
                    yield st, cell, d


def main(argv):
    sys.path.insert(0, "src")
    from civ import serv_global as sg
    from civ import serv_helper_request as shr
    from civ.generation import json_bytes
    sg.code_identity = lambda api: AnyCode()
    empty = STORED_WT / sg.native.EMPTY_INIT.relative_to(Path.cwd().resolve())
    if empty.stat().st_size != 0 or sg.native.EMPTY_INIT.stat().st_size != 0:
        raise SystemExit("empty.init is not empty")
    sg.native.EMPTY_INIT = empty
    api = sg.request_api()
    out = Path(argv[argv.index("--out") + 1]) if "--out" in argv[:-1] else None
    rows = []
    for st, cell, d in runs():
        row = {"stage": st, "cell": cell.name, "run": d.name}
        try:
            record, job = sg.checked(d, api)
            state = sg.predecessor(d, job, record, api)
            sst = sg.sst_state(d, job, state, depth=sg.depth_of(record))
            bundle = sg.bundle_of(record, job, state, sst, api)
            stored = (d / "request-bundle.json").read_bytes()
            row["bundle_equal"] = json_bytes(bundle) == stored
            req_path = cell / REQUEST.get(d.name, f"{d.name}-request.json")
            request = api.rebuild(json.loads(stored)).payload
            row["request_file"] = req_path.name
            row["request_equal"] = req_path.is_file() and request == req_path.read_bytes()
            variant = sg.bundle_of(dict(record, anomaly_listing="every_anomaly"), job, state, sst, api)
            extra = sorted(set(variant) - set(bundle))
            same = all(variant[k] == bundle[k] for k in bundle)
            vreq = api.rebuild(variant)
            text = json.loads(vreq.payload)["instructions"]
            row["variant"] = {"extra_keys": extra, "rest_equal": same, "max_candidates": vreq.max_candidates,
                              "ends_with_addendum": text.endswith(shr.ANOMALY_INSTRUCTIONS),
                              "request_bytes": [len(request), len(vreq.payload)]}
            row["ok"] = bool(row["bundle_equal"] and row["request_equal"] and extra == ["anomaly_listing"] and same
                             and vreq.max_candidates == 4 and row["variant"]["ends_with_addendum"])
        except Exception as exc:                                    # reported, never hidden
            row.update(ok=False, error=f"{type(exc).__name__}: {exc}"[:600])
        rows.append(row)
        print(json.dumps(row, sort_keys=True), flush=True)
    summary = {"runs": len(rows), "ok": sum(r["ok"] for r in rows),
               "bundle_equal": sum(bool(r.get("bundle_equal")) for r in rows),
               "request_equal": sum(bool(r.get("request_equal")) for r in rows), "rows": rows}
    if out:
        with open(out, "x") as f:
            f.write(json.dumps(summary, indent=1, sort_keys=True) + "\n")
    print(json.dumps({k: v for k, v in summary.items() if k != "rows"}))
    return 0 if rows and summary["ok"] == len(rows) else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
