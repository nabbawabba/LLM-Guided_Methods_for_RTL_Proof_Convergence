"""Server-side, read-only Stage X extension of stage-v/tools/rv_rounds.py (zero Jasper, zero model). rx_show.py sends
rv_rounds.py (unchanged, its __main__ block disabled) followed by this file over ssh:
  ssh eda-N python3 -B - CELL_DIR... < (rv_rounds.py + rx_rounds.py)
Per C round it adds the divergence report of the round (record of its diverge phase: verdict, first infeasible frame,
blamed outputs, per-output horizons, wall time of the call) and, for every proposed, admitted and certified contract,
the cut outputs it references and whether it references a blamed output (the pinned source's own port parser,
serv_hierarchy_native.divergence_mentions / check_contract). Per cell it adds `convergence` (rx_convergence: per
original, the first round whose consumer shows no abstract counterexample). Nothing is written."""
import json  # noqa: F811
import os  # noqa: F811
from pathlib import Path  # noqa: F811
import sys  # noqa: F811

try:
    SITE_ROOT = os.environ.get("CIV_SITE_ROOT") or open(os.path.expanduser("~/.civ_site_root")).read().strip()
except OSError:
    SITE_ROOT = ""
if not SITE_ROOT.startswith("/"):
    raise SystemExit("set CIV_SITE_ROOT (or ~/.civ_site_root) to the absolute project root on the hosts")
RX_WORKTREE = SITE_ROOT + "/worktrees/rfram-stagex-87a07f1"
sys.path[:0] = [f"{RX_WORKTREE}/src", RX_WORKTREE]
try:
    from civ import serv_hierarchy_native as rx_native  # noqa: E402
    from civ import serv_hierarchy as rx_h  # noqa: E402
except Exception as exc:  # noqa: BLE001
    rx_native, RX_ERROR = None, repr(exc)
else:
    RX_ERROR = None


def rx_ports(boundary, contract, shapes):
    """Cut outputs the contract references: the pinned parser under its own shape (or, for a proposed candidate,
    the shape it was admitted under, else each shape in turn); a by-name match only if no shape parses it."""
    import re
    outputs = {p.name for p in boundary.outputs}
    for shape in [contract.get("shape")] + [x for x in shapes if x != contract.get("shape")]:
        try:
            return sorted(set(rx_h.check_contract(contract["expression"], boundary, shape)) & outputs), "parsed"
        except Exception:  # noqa: BLE001
            continue
    return sorted(p for p in outputs if re.search(rf"\b{re.escape(p)}\b", contract["expression"])), "by_name"


def rx_divergence(entry):
    path = entry.get("divergence")
    if not path:
        return None
    rec = load(Path(path) / "record.json") or {}
    rep = rec.get("report") or {}
    call = rec.get("call") or {}
    return {"phase": Path(path).name, "usable": rec.get("usable"), "problems": rec.get("problems"),
            "verdict": rep.get("verdict"), "first_infeasible_frame": rep.get("first_infeasible_frame"),
            "blame": rep.get("blame"), "blamed_outputs": rep.get("blamed_outputs") or [],
            "allowed_values": rep.get("allowed_values"),
            "horizons": {k: v.get("first_infeasible_frame") if v.get("state") == "ok" else v.get("state")
                         for k, v in (rep.get("horizons") or {}).items()},
            "probes": len(rep.get("probes") or []),
            "skipped": sum(1 for p in rep.get("probes") or [] if p.get("status") == "skipped"),
            "elapsed_seconds_including_queue": call.get("elapsed_seconds_including_queue"),
            "queue_seconds": call.get("queue_seconds"), "run_id": call.get("run_id"),
            # relevance variant (rc / rca) only
            "headline": rep.get("headline"),
            "relevant_outputs": (rep.get("relevance") or {}).get("relevant_outputs"),
            "out_of_cone_outputs": (rep.get("relevance") or {}).get("out_of_cone_outputs"),
            "relevance_available": (rep.get("relevance") or {}).get("available"),
            "coupled_by_contracts": (rep.get("relevance") or {}).get("coupled_by_contracts"),
            "relevance_phase": Path(rec["relevance_phase"]).name if rec.get("relevance_phase") else None,
            "relevance_seconds": ((load(Path(rec["relevance_phase"]) / "record.json") or {}).get("call") or {})
            .get("elapsed_seconds_including_queue") if rec.get("relevance_phase") else None}


def rx_main(cell_dir):
    out = main(cell_dir)
    loop = load(Path(cell_dir) / "loop" / "loop.json") or {}
    out["divergence_setting"] = loop.get("divergence")
    boundary = None
    if rx_native is not None:
        try:
            boundary = rx_native.boundary_of(Path(cell_dir) / "job")
        except Exception as exc:  # noqa: BLE001
            out["rx_error"] = repr(exc)[:300]
    for row, entry in zip(out.get("rounds", []), loop.get("rounds", [])):
        if row["kind"] != "C":
            continue
        dv = rx_divergence(entry)
        row["divergence"] = dv
        row["divergence_mentions_recorded"] = entry.get("divergence_mentions")
        row["relevance_mentions_recorded"] = entry.get("relevance_mentions")
        blamed = set((dv or {}).get("blamed_outputs") or [])
        relevant = (dv or {}).get("relevant_outputs")
        resp = entry.get("response") or {}
        norm = load(resp.get("response")) if resp.get("response") else None
        proposed = (norm or {}).get("candidates", []) if isinstance(norm, dict) else []
        admitted = (load(resp.get("contracts")) or {}).get("contracts", []) if resp.get("contracts") else []
        prov = load(Path(entry["provider"]) / "record.json") if entry.get("provider") else None
        proved = {c.get("name") for c in (prov or {}).get("contracts", []) if c.get("verdict") in ("proved", "proven")}
        shape_of = {c.get("expression"): c.get("shape") for c in admitted}
        shapes = [None, "hold_v1", "capture_v1", "prev_v1", "hist_v1"]
        refs = []
        for kind, items in (("proposed", proposed), ("admitted", admitted)):
            for c in items:
                c = dict(c, shape=c.get("shape") or shape_of.get(c.get("expression")))
                ports, how = (rx_ports(boundary, c, shapes) if boundary is not None and c.get("expression")
                              else (None, None))
                refs.append({"kind": kind, "name": c.get("name") or c.get("id"), "shape": c.get("shape"),
                             "ports": ports, "ports_by": how,
                             "mentions_blamed": bool(set(ports) & blamed) if ports is not None else None,
                             "mentions_relevant": bool(set(ports) & set(relevant))
                             if ports is not None and relevant is not None else None,
                             "certified": kind == "admitted" and c.get("name") in proved})
        row["contract_refs"] = refs
    out["convergence"] = rx_convergence(out.get("rounds", []))
    out["rx"] = RX_ERROR or "ok"
    return out


def rx_convergence(rounds):
    """Per original (Stage X2): the first round whose consumer shows no abstract counterexample for it, with its
    verdict there, the contracts certified in earlier rounds (the ones that consumer assumes) and the names the
    consumer itself records as assumed. Round k's consumer is the retry consumer of round k-1. If no consumer does,
    the last round's own retry verdicts (progress.retry_targets) are used, as rv_rounds does for both originals."""
    certified, per = [], {}
    for row in rounds:
        con = row.get("consumer") or {}
        for t in ("rd", "pc"):
            verdict = ((con.get("targets") or {}).get(t) or {}).get("verdict")
            if t not in per and verdict is not None and verdict != "abstract_cex_unresolved":
                per[t] = {"round": row["round"], "via": "consumer", "consumer": con.get("phase"), "verdict": verdict,
                          "certified_before": list(certified), "assumed_by_consumer": con.get("assumed_contracts")}
        if row.get("kind") == "C":
            for c in row.get("admitted") or []:
                if ((row.get("provider") or {}).get(c.get("name")) or {}).get("verdict") in ("proved", "proven"):
                    certified.append({"round": row["round"], "name": c.get("name"), "shape": c.get("shape"),
                                      "expression": c.get("expression")})
    tail = ((rounds[-1] if rounds else {}).get("progress") or {}).get("retry_targets") or {}
    for t in ("rd", "pc"):
        if t not in per and tail.get(t) not in (None, "abstract_cex_unresolved"):
            per[t] = {"round": rounds[-1]["round"], "via": "retry of the last round (progress.retry_targets)",
                      "consumer": None, "verdict": tail[t], "certified_before": list(certified),
                      "assumed_by_consumer": None}
    return {"targets": per, "certified_total": len(certified),
            "c_rounds_used": sum(1 for r in rounds if r.get("kind") == "C")}


print(json.dumps([rx_main(d) for d in sys.argv[1:]], indent=1, default=str))
