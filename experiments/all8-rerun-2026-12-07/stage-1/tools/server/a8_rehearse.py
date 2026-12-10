#!/usr/bin/env python3
"""All-8 stage 1 no-model rehearsal (server side; run from the all-8 worktree with PYTHONPATH=.:src, cadencerc sourced).

  python3 -B a8_rehearse.py --ws <fp> --out <fp>/artifacts/all8-rerun-20261207/stage-1/rehearsal/<id> \
      --case serv_insn_add --driving rd --response <stored normalized response JSON>

Native Jasper calls, one at a time through the shared gate (runner.run), on a fresh job and global run:
  start (job.json engine_jobs 8) -> init (--consumer-jobs 8 --h-proof-jobs 8, strengthen) -> P0 -> SST -> gate ->
  direct H proof of each eligible helper -> retry -> child init (no Jasper; must state the width; a mismatched child
  init must refuse) -> if the retry leaves the driving target pending and --child-response is given: child SST ->
  child gate -> child H proofs -> child retry -> one stock consumer phase of the job (job width 8, no readback).
No model call: the helper candidates are a STORED earlier response (its ids and expressions), and the provider-turn
binding (serv_cti.provider_binding) is replaced IN THIS PROCESS ONLY by a stub that returns a labelled
`rehearsal: stored response, no model turn` record. Everything else (rebuild, admission, gate, checks, re-derivation)
is the real code. The rehearsal is not evaluation evidence; its records live only under --out.
Writes <out>/rehearsal.json and prints it.
"""
import argparse
import json
from pathlib import Path
import sys
import time

from civ import generation, serv_cti as cti, serv_global as sg, serv_hierarchy_native as native

WIDTH = 8


def stub_binding(artifacts, request_bytes, response_bytes, declared):
    return {"artifacts": "rehearsal: stored response, no model turn", "declared": dict(declared),
            "model": "rehearsal-no-model", "artifact_sha256": None}


def run_row(stage_dir, batch="root"):
    call = json.loads((Path(stage_dir) / "call.json").read_bytes())
    result, manifest = cti.reread(stage_dir)
    rb = manifest.get("width_readback")
    lines = None
    if rb:
        lines = [l.strip() for l in (Path(result["run_dir"]) / rb).read_text().splitlines() if l.strip()]
    return {"batch": batch, "stage": Path(stage_dir).name, "run_id": result["run_id"], "manifest_engine_jobs": manifest.get("engine_jobs"),
            "width_readback": rb, "readback": lines, "elapsed": call.get("elapsed_seconds_including_queue"),
            "width_problems": cti.width_problems(result, manifest, WIDTH) if rb else ["no readback declared"]}


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("--ws", required=True)
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--case", required=True)
    p.add_argument("--driving", required=True, choices=("rd", "pc"))
    p.add_argument("--response", required=True, type=Path)
    p.add_argument("--child-response", type=Path, help="stored response for the child batch (optional)")
    p.add_argument("--unpinned", action="store_true",
                   help="start the job without --driving-property (stock order rd, pc), as a8_gd.py does")
    p.add_argument("--skip-consumer", action="store_true")
    a = p.parse_args(argv)
    out = a.out.resolve()
    if out.exists():
        raise SystemExit(f"{out} exists: a rehearsal directory is fresh")
    out.mkdir(parents=True)
    rep = {"rehearsal": "all-8 stage 1, no model", "started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
           "case": a.case, "driving": a.driving, "stub": "serv_cti.provider_binding (this process only)",
           "stages": [], "steps": {}}

    def save():
        (out / "rehearsal.json").write_text(json.dumps(rep, indent=1, sort_keys=True, default=str) + "\n")
    cti.provider_binding = stub_binding
    job, root = out / "job", out / "root"
    pin = [] if a.unpinned else ["--driving-property", a.driving]
    rep["job_pin"] = None if a.unpinned else a.driving
    rc = native.main(["start", "--case", a.case, "--boundary", "rf_ram", "--serv-cill-exp",
                      f"{a.ws}/references/cill-exp", "--job", str(job), "--workspace-root", a.ws]
                     + pin + ["--engine-jobs", str(WIDTH)])
    rep["steps"]["start"] = {"rc": rc, "job_engine_jobs": native.job_record(job).get("engine_jobs")}
    flow = sg.init(job, a.ws, root, helper_objective="strengthen", h_proof_jobs=WIDTH, consumer_jobs=WIDTH)
    rep["steps"]["init"] = {"consumer_jobs": flow.get("consumer_jobs"), "h_proof_jobs": flow.get("h_proof_jobs")}
    save()
    p0 = sg.p0(root)
    rep["steps"]["p0"] = {"problems": p0["problems"], "driving": p0["driving"],
                          "targets": {t: r["outcome"] for t, r in p0["targets"].items()}}
    rep["stages"].append(run_row(root / "p0", "root"))
    save()
    if p0["driving"] is None:
        rep["stopped"] = "no driving target pending after P0"
        save()
        return 0
    s = sg.sst(root)
    rep["steps"]["sst"] = {"verdict": s["verdict"], "problems": s["problems"], "target": s.get("target")}
    rep["stages"].append(run_row(root / "sst"))
    save()
    if s["verdict"] != "cti":
        rep["stopped"] = f"SST verdict {s['verdict']}"
        save()
        return 0
    api = sg.request_api()
    declared = {"model": "rehearsal-no-model", "effort": "none", "session_id": "rehearsal"}

    def batch(run, response_path, tag):
        """bundle -> gate on the stored response -> direct H proof of each eligible helper -> retry (if any proved)."""
        bundle = sg.bundle(run)
        turn = out / f"turn-{tag}"
        turn.mkdir()
        (turn / "artifacts").mkdir()
        request = api.rebuild(json.loads(json.dumps(bundle))).payload
        stored = json.loads(Path(response_path).read_bytes())
        cands = [{k: c[k] for k in ("id", "expression", "rationale", "signals")} for c in stored["candidates"]]
        (turn / "request.json").write_bytes(request)
        (turn / "response.json").write_bytes(generation.json_bytes({"candidates": cands}))
        rep["steps"][f"{tag}:response"] = {"source": str(response_path), "candidates": [c["id"] for c in cands]}
        g = sg.gate(run, turn / "request.json", turn / "response.json", turn / "artifacts", declared)
        rep["steps"][f"{tag}:gate"] = {"problems": g["problems"], "rows": g["rows"]}
        rep["stages"].append(run_row(Path(run) / "gate", tag))
        save()
        proved = []
        for cid, row in g["rows"].items():
            if not row.get("eligible"):
                continue
            d = sg.h_proof(run, cid)
            rep["steps"][f"{tag}:h-proof-{cid}"] = {"verdict": d["verdict"], "problems": d["problems"],
                                                    "policy": d["policy"]}
            rep["stages"].append(run_row(Path(run) / f"h-proof-{cid}", tag))
            save()
            if d["verdict"] == "proved_global":
                proved.append(cid)
        if not proved:
            rep["steps"][f"{tag}:retry"] = "not launched: no helper proved"
            save()
            return None
        r = sg.retry(run)
        rep["steps"][f"{tag}:retry"] = {"problems": r["problems"],
                                        "targets": {t: x["outcome"] for t, x in r["targets"].items()},
                                        "helpers": [x["assume"] for x in r["helpers"]]}
        rep["stages"].append(run_row(Path(run) / "retry", tag))
        save()
        return r

    r = batch(root, a.response, "root")
    if r is not None:
        child = {}
        for name, kw in (("mismatch", {}), ("declared", {"consumer_jobs": WIDTH})):
            try:
                f = sg.init(job, a.ws, out / f"child-{name}", parent=root, helper_objective="strengthen",
                            h_proof_jobs=WIDTH, **kw)
                child[name] = {"consumer_jobs": f.get("consumer_jobs"), "h_proof_jobs": f.get("h_proof_jobs"),
                               "refused": None}
            except sg.GlobalRefused as exc:
                child[name] = {"refused": str(exc)}
        rep["steps"]["child_init"] = child
        save()
        open_after = r["targets"].get(p0["driving"], {}).get("outcome") == "pending"
        rep["steps"]["root_retry_leaves_driving_open"] = open_after
        if open_after and a.child_response and child["declared"]["refused"] is None:
            croot = out / "child-declared"
            cs = sg.sst(croot)
            rep["steps"]["child:sst"] = {"verdict": cs["verdict"], "problems": cs["problems"], "target": cs.get("target")}
            rep["stages"].append(run_row(croot / "sst", "child"))
            save()
            if cs["verdict"] == "cti":
                batch(croot, a.child_response, "child")
            else:
                rep["steps"]["child:stopped"] = f"SST verdict {cs['verdict']}"
        save()
    if not a.skip_consumer:
        directory, result, call = native.run_phase(job, "consumer", native.consumer_script(job, native.boundary_of(job), []),
                                                   "consumer", a.ws)
        manifest = json.loads((Path(result["run_dir"]) / "manifest.json").read_text())
        rep["steps"]["job_consumer_phase"] = {"run_id": result["run_id"], "manifest_engine_jobs": manifest.get("engine_jobs"),
                                              "call_engine_jobs": call["engine_jobs"], "outcome": result["outcome"]}
    rep["finished_utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    rep["ok"] = (all(not s_["width_problems"] and s_["manifest_engine_jobs"] == WIDTH for s_ in rep["stages"])
                 and rep["steps"]["start"]["job_engine_jobs"] == WIDTH
                 and (a.skip_consumer or rep["steps"]["job_consumer_phase"]["manifest_engine_jobs"] == WIDTH))
    save()
    print(json.dumps(rep, indent=1, sort_keys=True, default=str))
    return 0


if __name__ == "__main__":
    sys.dont_write_bytecode = True
    raise SystemExit(main())
