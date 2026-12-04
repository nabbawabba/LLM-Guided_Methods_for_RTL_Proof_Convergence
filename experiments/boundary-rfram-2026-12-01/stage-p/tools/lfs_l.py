#!/usr/bin/env python3
"""Stage L final (copy of stage-i/tools/lfs_i.py plus opt-in imported global helpers for the M2 arm).

Stage L additions (absent options = the Stage I behaviour): `--imports-spec FILE` (the global cell's certificates,
shared final run and its prefix end F) re-verified here by rl_imports.verify_all against each helper's own direct proof
record; the verified helpers are assumed in the CUT final after the contracts (native.cut_final(..., imported=...));
`--offset F` is recorded. Imported helpers are refused with --final connected/both.

Stage I text follows. Stage I final for one finished BC/M1 cell: CUT final, CONNECTED final, or both (cut first).

Run on the EDA server from the pinned, clean worktree (cwd), with lfs_w8.py (the accepted local final tool,
unchanged bytes), fwwidth.py and sessiontime.py staged beside this file:

  PYTHONPATH=.:src python3 -B lfs_i.py plan WS CELL --seconds S --final cut  ...   # zero Jasper, writes nothing
  PYTHONPATH=.:src python3 -B lfs_i.py run  WS CELL --seconds S --final cut|connected|both [--cut-share F] \
      --jobs 8 --cell-area A --out-area O --worktree W --commit C

Assumptions are re-derived exactly as lfs_w8.collect does (gate-bound providers + transfer for C; load_local for
H); nothing saved by the cell is trusted as text, and the cell tree is hashed before and after.

  cut        native.cut_final (pinned source): the stock consumer script of both original targets with exactly
             those C and H assumed, one prove limit = S, Jasper -on_determined stamps; verdicts by the stock
             consumer classification (cut, roster, policy, transfer). Credit time per target = its determination
             stamp. Session-time brackets from console.log are added for comparison.
  connected  lfs_w8's connected final (derive_script/classify), unchanged, at --jobs; credit time = call end
             (an upper bound; the connected script has no per-target stamp).
  both       cut with floor(S * share) s, then connected with what is left of S (minus 5 s), if at least 30 s.

Output: <WS>/<out-area>/<cell>-<final>-<S>s/{cut,connected}/... and result.json (exclusive). Every per-target time
is given in seconds from this tool's start (tool_start_epoch_ms on the server clock); the caller adds its own
dispatch offset. Exit 0 = plan_ok or completed, 2 = refused.
"""
import argparse
import json
import math
import os
from pathlib import Path
import sys
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import lfs_w8 as base  # noqa: E402  (the accepted local final tool, staged unchanged beside this file)

FINALS = ("cut", "connected", "both")
CONNECTED_MARGIN, CONNECTED_MIN = 5, 30
STRIP_C = ("round",)
STRIP_H = ("round", "names_in_cut_instance")


def strip(rows, keys):
    return [{k: v for k, v in r.items() if k not in keys} for r in rows]


def epoch_ms():
    return int(time.time() * 1000)


def cut_part(d, job, ws, mapping, seconds, jobs, out, t0_ms, imported=()):
    """One cut final; returns (report, problems)."""
    import fwwidth
    import sessiontime
    contracts, local = strip(mapping["contracts_full"], STRIP_C), strip(mapping["helpers_full"], STRIP_H)
    call, ev = (d.native.cut_final(job, ws, contracts, local, seconds, jobs, out, imported=imported) if imported
                else d.native.cut_final(job, ws, contracts, local, seconds, jobs, out))
    problems = list(ev.get("problems") or [])
    width = fwwidth.evidence(call["run_dir"], jobs)
    problems += width["problems"]
    console = Path(call["run_dir"]) / "console.log"
    brackets = sessiontime.brackets(console.read_text(errors="replace")) if console.is_file() else []
    targets = {}
    for choice, row in (ev.get("targets") or {}).items():
        stamp = ((ev.get("stamps") or {}).get("targets") or {}).get(choice) or {}
        prop = str(row.get("property", "")).removeprefix("<embedded>::")
        at = stamp.get("determined_epoch_ms")
        targets[choice] = {
            "verdict": row.get("verdict"), "engine": stamp.get("engine"),
            "engine_local_seconds": stamp.get("engine_local_seconds"),
            "determined_time_source": stamp.get("determined_time_source"),
            "determined_seconds_from_prove_start": stamp.get("determined_seconds_from_prove_start"),
            "seconds_from_tool_start": None if at is None else (at - t0_ms) / 1000,
            "session_brackets": [b for b in brackets if b["property"].removeprefix("<embedded>::") == prop],
            "credited_kind": "proved_on_cut_under_certified_assumptions"
            if row.get("verdict") == "proved" and ev.get("usable") and not problems else None}
    return {"call": call, "evidence": {k: ev.get(k) for k in ("usable", "cut_valid", "problems", "transfer",
                                                                 "run_clean", "budget", "stamps", "imported_helpers")
                                       if k in ev},
            "width": width, "targets": targets, "assumed": {"contracts": [c["assume"] for c in contracts],
                                                            "local_helpers": [x["assume"] for x in local],
                                                            "imported_helpers": [x["assume"] for x in imported]}}, problems


def connected_part(d, job, ws, mapping, seconds, jobs, out, t0_ms):
    base.FINAL_JOBS = jobs                      # process-local: the connected final's own width check
    import fwwidth
    script, info = base.derive_script(d, job, mapping["assumptions"], seconds)
    out.mkdir(parents=True)
    d.native.write_new(out / "script.tcl", script)
    label = d.sg.label(job, f"final_local_{seconds}s")
    watchdog = seconds + 120.0
    result = d.runner.run(out / "script.tcl", label, timeout=watchdog, jobs=jobs, workspace_root=str(ws),
                          queue_timeout=d.native.QUEUE_TIMEOUT_SECONDS, width_readback=True)
    end_ms = epoch_ms()
    manifest = json.loads((Path(result["run_dir"]) / "manifest.json").read_bytes())
    call = {"run_id": result["run_id"], "run_dir": result["run_dir"], "label": label, "outcome": result["outcome"],
            "returncode": result["returncode"], "queue_seconds": manifest.get("queue_seconds"),
            "elapsed_seconds_including_queue": result["elapsed_seconds"], "engine_jobs": manifest.get("engine_jobs"),
            "prove_limit_seconds": seconds, "clean": d.helper_flow.clean_result(result)}
    d.native.write_new(out / "call.json", d.json_bytes(call))
    problems, targets = base.classify(d, out, script, label, watchdog, seconds, mapping["assumptions"],
                                      mapping["jasper_version"])
    width = fwwidth.evidence(result["run_dir"], jobs)
    problems += width["problems"]
    for row in targets.values():
        row["seconds_from_tool_start"] = (end_ms - t0_ms) / 1000 if str(row.get("outcome", "")).startswith("proved") else None
        row["determined_time_source"] = "connected_call_end_upper_bound"
    return {"call": call, "script": info, "width": width, "targets": targets}, problems


def collect_full(d, cell, ws):
    """lfs_w8.collect, plus the full re-derived C / H records (its report keeps only selected keys)."""
    captured = {}
    native = d.native
    orig_certified, orig_local = native.load_certified, native.load_local

    def load_certified(*a, **k):
        out = orig_certified(*a, **k)
        captured.setdefault("certified", []).extend(out)
        return out

    def load_local(*a, **k):
        out = orig_local(*a, **k)
        captured.setdefault("local", []).extend(out)
        return out
    native.load_certified, native.load_local = load_certified, load_local
    try:
        mapping = base.collect(d, cell, ws)
    finally:
        native.load_certified, native.load_local = orig_certified, orig_local
    keep_c = {c["assume"] for c in mapping["contracts"]}
    keep_h = {x["assume"] for x in mapping["local_helpers"]}
    full_c, seen = [], set()
    for c in captured.get("certified", []):
        if c["assume"] in keep_c and c["assume"] not in seen:
            seen.add(c["assume"])
            full_c.append(c)
    full_h, seen = [], set()
    for x in captured.get("local", []):
        if x["assume"] in keep_h and x["assume"] not in seen:
            seen.add(x["assume"])
            full_h.append(x)
    # the order of the stock mapping (it names the assumptions in that order)
    full_c.sort(key=lambda c: [r["assume"] for r in mapping["contracts"]].index(c["assume"]))
    full_h.sort(key=lambda x: [r["assume"] for r in mapping["local_helpers"]].index(x["assume"]))
    if [c["assume"] for c in full_c] != [c["assume"] for c in mapping["contracts"]] or \
            [x["assume"] for x in full_h] != [x["assume"] for x in mapping["local_helpers"]]:
        raise base.Refused("mapping", "the full C/H records do not match the stock mapping")
    mapping["contracts_full"], mapping["helpers_full"] = full_c, full_h
    return mapping


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("mode", choices=("plan", "run"))
    p.add_argument("ws")
    p.add_argument("cell")
    p.add_argument("--seconds", type=int, required=True)
    p.add_argument("--final", choices=FINALS, required=True)
    p.add_argument("--cut-share", type=float, default=0.5, help="both: the cut final's share of --seconds")
    p.add_argument("--jobs", type=int, default=8, choices=(2, 4, 8))
    p.add_argument("--cell-area", required=True)
    p.add_argument("--out-area", required=True)
    p.add_argument("--worktree", required=True)
    p.add_argument("--commit", required=True)
    p.add_argument("--imports-spec", help="Stage L M2: global-cell certificates to import (re-verified here)")
    p.add_argument("--offset", type=float, help="Stage L M2: the global cell's shared-prefix end F (recorded)")
    a = p.parse_args(argv)
    if a.imports_spec and a.final != "cut":
        p.error("imported helpers are supported with --final cut only")
    if not base.CELL.fullmatch(a.cell) or not 1 <= a.seconds <= 86400 or not 0 < a.cut_share < 1:
        p.error("bad cell id, --seconds (1..86400) or --cut-share (0..1)")
    t0, t0_ms = time.monotonic(), epoch_ms()
    ws = Path(a.ws).resolve()
    wt, cell = (ws / a.worktree).resolve(), ws / a.cell_area / a.cell
    out = ws / a.out_area / f"{a.cell}-{a.final}-{a.seconds}s"
    report = {"adapter": "stage-i local final", "cell": a.cell, "mode": a.mode, "final": a.final,
              "seconds": a.seconds, "cut_share": a.cut_share if a.final == "both" else None, "jobs": a.jobs,
              "tool_start_epoch_ms": t0_ms, "original_cell": str(cell),
              "out": None if a.mode == "plan" else str(out), "launched": False, "status": None, "parts": {}}
    before, created, problems = None, False, []
    try:
        if Path.cwd().resolve() != wt:
            raise base.Refused("source", f"run from {wt} with PYTHONPATH=.:src")
        report["source"] = base.git_state(wt)
        if not report["source"]["head"].startswith(a.commit) or not report["source"]["clean"]:
            raise base.Refused("source", f"worktree is not clean {a.commit}: {report['source']}")
        d = base.frozen()
        if not Path(d.sg.__file__).resolve().is_relative_to(wt / "src"):
            raise base.Refused("source", "civ is not imported from the pinned worktree")
        if not hasattr(d.native, "cut_final"):
            raise base.Refused("source", "the pinned worktree has no native.cut_final")
        if out.resolve().is_relative_to(cell.resolve()):
            raise base.Refused("output", "output inside the original cell")
        before = base.tree_digest(cell)
        mapping = collect_full(d, cell, str(ws))
        imported = []
        if a.imports_spec:
            import rl_imports
            spec = json.loads(Path(a.imports_spec).read_text())
            verified = rl_imports.verify_all(str(ws), spec)
            report["imports"] = {"spec": a.imports_spec, "offset_seconds_in_spec": spec.get("offset_seconds"),
                                 "offset_seconds": a.offset, "verified": verified}
            if verified["refused"] or not verified["imported"]:
                raise base.Refused("imports", f"imported helpers do not verify: {verified['refused']}")
            if a.offset is None or spec.get("offset_seconds") is None or abs(a.offset - spec["offset_seconds"]) > 1e-6:
                raise base.Refused("imports", "--offset differs from the spec's shared-prefix end F")
            imported = d.native.check_imported(verified["imported"], d.native.boundary_of(Path(mapping["job"])))
        job = Path(mapping["job"])
        report["mapping"] = {k: v for k, v in mapping.items() if k not in ("assumptions", "contracts_full",
                                                                           "helpers_full")}
        cut_s = a.seconds if a.final == "cut" else math.floor(a.seconds * a.cut_share) if a.final == "both" else 0
        if a.mode == "plan":
            if a.final in ("cut", "both"):
                script = d.native.cut_final_script(job, d.native.boundary_of(job),
                                                   strip(mapping["contracts_full"], STRIP_C),
                                                   strip(mapping["helpers_full"], STRIP_H), cut_s, imported)
                report["parts"]["cut"] = {"seconds": cut_s, "script_sha256": base.sha_bytes(script)}
            if a.final in ("connected", "both"):
                _, info = base.derive_script(d, job, mapping["assumptions"], a.seconds - cut_s)
                report["parts"]["connected"] = {"seconds_at_most": a.seconds - cut_s, "script": info}
            report["status"] = "plan_ok"
        else:
            out.parent.mkdir(parents=True, exist_ok=True)
            out.mkdir()
            created = True
            report["launched"] = True
            if a.final in ("cut", "both"):
                part, more = cut_part(d, job, ws, mapping, cut_s, a.jobs, out / "cut", t0_ms, imported)
                part["seconds"] = cut_s
                report["parts"]["cut"] = part
                problems += [f"cut: {x}" for x in more]
            if a.final in ("connected", "both"):
                left = a.seconds if a.final == "connected" else \
                    math.floor(a.seconds - (time.monotonic() - t0) - CONNECTED_MARGIN)
                if left >= CONNECTED_MIN:
                    part, more = connected_part(d, job, ws, mapping, left, a.jobs, out / "connected", t0_ms)
                    part["seconds"] = left
                    report["parts"]["connected"] = part
                    problems += [f"connected: {x}" for x in more]
                else:
                    report["parts"]["connected"] = {"skipped": f"only {left} s left (< {CONNECTED_MIN})"}
            report["targets"] = {}
            for t in ("rd", "pc"):
                rows = []
                for name in ("cut", "connected"):
                    row = ((report["parts"].get(name) or {}).get("targets") or {}).get(t)
                    if not row:
                        continue
                    proved = (row.get("credited_kind") is not None) if name == "cut" else \
                        str(row.get("outcome", "")).startswith("proved") and not any(
                            x.startswith("connected") for x in problems)
                    rows.append({"part": name, "proved": bool(proved),
                                 "seconds_from_tool_start": row.get("seconds_from_tool_start") if proved else None,
                                 "time_source": row.get("determined_time_source"),
                                 "verdict": row.get("verdict") or row.get("outcome")})
                first = min((r for r in rows if r["proved"]), key=lambda r: r["seconds_from_tool_start"], default=None)
                report["targets"][t] = {"proved": first is not None, "first": first, "parts": rows}
            report["problems"] = problems
            if problems:
                raise base.Refused("verify", f"native run does not verify: {problems}")
            report["status"] = "completed"
    except FileExistsError as exc:
        report["status"], report["refusal"] = "refused", {"where": "output", "reason": f"exists: {exc}"}
    except base.Refused as exc:
        report["status"], report["refusal"] = "refused", {"where": exc.where, "reason": exc.reason}
    except Exception as exc:          # recorded, never retried
        report["status"] = "refused"
        report["refusal"] = {"where": "exception", "reason": f"{type(exc).__name__}: {exc}"}
    finally:
        if before is not None:
            after = base.tree_digest(cell)
            report["immutability"] = {"before": before, "after": after, "unchanged": before == after}
            if before != after:
                report["status"] = "refused"
                report["refusal"] = {"where": "immutability", "reason": "original cell tree changed"}
        if "source" in report:
            try:
                end = base.git_state(wt)
                report["source_after"] = end
                if end != report["source"]:
                    report["status"], report["refusal"] = "refused", {"where": "source", "reason": "worktree changed"}
            except base.Refused as exc:
                report["source_after"] = {"error": exc.reason}
        report["tool_wall_seconds"] = time.monotonic() - t0
        data = json.dumps(report, indent=2, sort_keys=True, default=str) + "\n"
        if created:
            with (out / "result.json").open("x") as f:
                f.write(data)
        sys.stdout.write(data)
    return 0 if report["status"] in ("plan_ok", "completed") else 2


if __name__ == "__main__":
    raise SystemExit(main())
