"""prospective-siblings pure rules (README.md): stdlib only; no civ, ssh, Jasper or model.

Rehearsal: derive the zero-solver rehearsal's prem.py arguments from the authentic records (hard-fork/siblings/gate.json
and the accepted cw-sw-1 cell.json), then check prem.py's dry outputs against those records and against the logged
width-two scripts. Field: the sibling-specific validity rules, the per-cell reading and the separate call accounting.
"""
import hashlib
import importlib.util
from pathlib import Path, PurePosixPath
import re

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("ps_fs_pure", HERE.parents[1] / "fresh-sibling" / "tools" / "fs_pure.py")
fsp = importlib.util.module_from_spec(_spec)        # the accepted premise rules, by path (not registered as fs_pure)
_spec.loader.exec_module(fsp)

SELECT_WALL_MAX = 20.0          # mg.H_OVERHEAD: the decision runs before the fork, so its wall shrinks A for both routes
PREMISE_LINE = re.compile(r"^assume -name " + fsp.PREMISE + r"\d+ ")
PREMISE_VERDICTS = {"bh": {"proved_under_premises", "pending_long", "refuted_global"},
                    "m2": {"proved_cut_under_premises", "pending", "abstract_cex_under_premises"}}
SIBLING_DECISIONS = (None, "no_certified_sibling", "selected", "no_admissible_premise")


def sha(data):
    return hashlib.sha256(data).hexdigest()


# --- rehearsal --------------------------------------------------------------------------------------------------

def rehearsal_binding(gate, record, fp):
    """prem.py's zero-write arguments for the saved fork, derived only from gate.json and the accepted cell record."""
    problems = []
    cell = PurePosixPath(gate["server_cell"])
    h_run = PurePosixPath(gate["h_global_run_dir"])
    run = h_run.name
    if h_run.parent != cell or run not in ("root", "child"):
        problems.append(f"the H run directory {h_run} is not <server cell>/root|child")
    root = [s["candidate_id"] for s in gate["s"] if s["batch"] == "root"]
    child = [s["candidate_id"] for s in gate["s"] if s["batch"] == "child"]
    if [s["batch"] for s in gate["s"]] != ["root"] * len(root) + ["child"] * len(child):
        problems.append("the facts are not in final order (root, then child)")
    if run == "root" and child:
        problems.append("a root fork cannot carry child facts")
    m = re.fullmatch(r"serv_insn_([a-z0-9]+)", str(record.get("case")))
    case = m.group(1) if m else None
    driving = (record.get("companion") or {}).get("lead")
    b2 = record.get("b2") or {}
    batch = b2.get("child" if run == "child" else "batch1") or {}
    checks = {"cell": (record.get("cell"), gate.get("cell")),
              "server cell": (record.get("server_cell"), gate.get("server_cell")),
              "case key": (case is not None, True),
              "driving": (driving in ("rd", "pc"), True),
              "primary audit": (record.get("audit_ok"), True),
              "fork": ((record.get("pair") or {}).get("classification"), "paired_conditional"),
              "server head": (record.get("server_head"), gate.get("pin")),
              "root facts": ((b2.get("batch1") or {}).get("certified"), root),
              "pending H": (batch.get("pending"), [gate["candidate_id"]])}
    if run == "child":
        checks["child facts"] = (batch.get("certified"), child)
    problems += [f"{k}: record {a!r} != expected {b!r}" for k, (a, b) in checks.items() if a != b]
    try:
        area = cell.parent.relative_to(PurePosixPath(fp)).as_posix()
    except ValueError:
        area = None
        problems.append(f"the server cell is not under {fp}")
    args = (["--ws", fp, "--case", case, "--server-cell", str(cell), "--driving", driving, "--run", run,
             "--candidate", gate["candidate_id"]]
            + ([x for c in root for x in ("--expect", c)] or ["--expect-none"])
            + [x for c in child for x in ("--expect-child", c)] + ["--dry", "--rehearsal-area", area])
    return {"args": [str(a) for a in args], "run": run, "case": case, "driving": driving, "area": area,
            "problems": problems}


def check_select(payload, gate, plan):
    """prem.py select --dry against gate.json (the production sibling truth) and the width-two premise lines."""
    payload = payload or {}
    if payload.get("status") != "dry":
        return [f"select status {payload.get('status')!r}, refusal {payload.get('refusal')}"]
    problems, adm, want = [], payload.get("admissible") or [], gate["s"]
    if [p.get("candidate_id") for p in adm] != [s["candidate_id"] for s in want]:
        problems.append(f"admissible {[p.get('candidate_id') for p in adm]} != gate {[s['candidate_id'] for s in want]}")
    else:
        for p, s in zip(adm, want):
            problems += [f"{s['candidate_id']}: {k} differs from the gate" for k in
                         ("batch", "helper_key", "expression", "direct_run_id") if p.get(k) != s.get(k)]
    if [p.get("assume") for p in adm] != [f"{fsp.PREMISE}{i}" for i in range(1, len(adm) + 1)]:
        problems.append(f"premise names {[p.get('assume') for p in adm]}")
    if payload.get("excluded"):
        problems.append(f"excluded {[(x.get('candidate_id'), x.get('reasons')) for x in payload['excluded']]}")
    if payload.get("s_certified") != [s["candidate_id"] for s in want]:
        problems.append(f"certified set {payload.get('s_certified')}")
    if payload.get("candidates") != [{"candidate_id": gate["candidate_id"],
                                      "expression_sha256": sha(gate["h_expression"].encode())}]:
        problems.append(f"pending H {payload.get('candidates')}")
    lines = fsp.premise_lines(adm) if all("assume" in p and "expression" in p for p in adm) else None
    for w, src in sorted((plan.get("sources") or {}).items()):
        if ((src.get("modified") or {}).get("2") or {}).get("premise_lines") != lines:
            problems.append(f"{w}: premise lines differ from the width-two script's")
    return problems


def normalize_premises(text):
    """Premise names and the order inside each contiguous premise block erased (labels only, never content)."""
    out, block = [], []
    for row in text.split("\n"):
        if PREMISE_LINE.match(row):
            block.append(PREMISE_LINE.sub(f"assume -name {fsp.PREMISE}* ", row))
            continue
        out += sorted(block)
        block = []
        out.append(row)
    return "\n".join(out + sorted(block))


def first_difference(a, b):
    x, y = a.decode(errors="replace").split("\n"), b.decode(errors="replace").split("\n")
    for i, (u, v) in enumerate(zip(x, y)):
        if u != v:
            return {"line": i + 1, "render": u[:300], "reference": v[:300]}
    return {"line": min(len(x), len(y)) + 1, "render_lines": len(x), "reference_lines": len(y)}


def check_render(payload, reference, reference_sha, modify, jobs, seconds):
    """One prem.py --render-only script against the logged width-two script. The only documented telemetry difference
    is engine-width's readback head/tail, so the render is widened by the accepted ew.modify (same jobs and limit)
    and must then equal the logged bytes. A label-only difference is reported, never passed automatically."""
    out = {"problems": [], "match": "different"}
    payload = payload or {}
    if payload.get("status") != "dry" or not payload.get("script"):
        out["problems"].append(f"render status {payload.get('status')!r}, refusal {payload.get('refusal')}")
        return out
    script = payload["script"].encode()
    out["render_sha256"] = sha(script)
    if sha(script) != payload.get("script_sha256"):
        out["problems"].append("the script differs from its reported sha256")
    if sha(reference) != reference_sha:
        out["problems"].append("the reference is not the logged width-two script")
        return out
    try:
        widened = modify(script, jobs, seconds)
    except ValueError as exc:
        out["problems"].append(f"ew.modify refused the render: {exc}")
        return out
    if widened == reference:
        out["match"] = "exact"
    elif normalize_premises(widened.decode()) == normalize_premises(reference.decode()):
        out["match"] = "premise_labels_only"
    else:
        out["first_difference"] = first_difference(widened, reference)
    return out


def rehearsal_report(calls, select_problems, renders, tree_before, tree_after):
    """pass: every check exact and the decision fast enough; parent_decision: only a label-order difference or a slow
    decision; fail: anything else (refusal, content difference, changed archived cell)."""
    problems = [f"{verb}: rc {c.get('rc')}" for verb, c in calls.items() if c.get("rc") != 0]
    problems += [f"select: {x}" for x in select_problems]
    for w, r in sorted(renders.items()):
        problems += [f"{w}: {x}" for x in r["problems"]]
    if not tree_before or tree_before != tree_after:
        problems.append("the archived cell could not be hashed or changed during the rehearsal")
    wall = (calls.get("select") or {}).get("wall")
    matches = {w: r["match"] for w, r in renders.items()}
    if problems or "different" in matches.values() or not matches:
        gate = "fail"
    elif set(matches.values()) == {"exact"} and wall is not None and wall <= SELECT_WALL_MAX:
        gate = "pass"
    else:
        gate = "parent_decision"
    return {"gate": gate, "problems": problems, "matches": matches, "select_wall": wall,
            "select_wall_max": SELECT_WALL_MAX, "tree": {"before": tree_before, "after": tree_after}}


# --- field --------------------------------------------------------------------------------------------------------

def sibling_problems(rec):
    """Technical failures of the sibling path in a finished cell (empty: valid, whatever the outcome)."""
    sib, branches, problems = rec.get("sibling") or {}, rec.get("branches") or {}, []
    status = sib.get("status")
    if status not in SIBLING_DECISIONS:
        problems.append(f"sibling decision ended {status!r}: {sib.get('refusal')}")
    if (status == "selected" and bool(sib.get("admissible"))) != bool(sib.get("treated")):
        problems.append(f"decision {status!r} with treated {sib.get('treated')!r}")
    if sib.get("treated"):
        for name in ("bh", "m2"):
            runs = (branches.get(name) or {}).get("premise_runs") or {}
            if sorted(runs) != sorted(sib.get("pending") or []):
                problems.append(f"{name}: premise runs {sorted(runs)} != pending {sib.get('pending')}")
            for cid, row in sorted(runs.items()):
                where, st = f"{name} premise query {cid}", row.get("status")
                if st == "guard_skipped":
                    continue
                if st != "completed" or row.get("rc") != 0:
                    problems.append(f"{where}: {st} rc {row.get('rc')} {row.get('refusal')}")
                elif row.get("problems"):
                    problems.append(f"{where}: {row['problems']}")
                elif row.get("verdict") not in PREMISE_VERDICTS[name]:
                    problems.append(f"{where}: verdict {row.get('verdict')!r}")
                elif row.get("audit_status") != "audit_ok" or row.get("audit_verdict") != row.get("verdict"):
                    problems.append(f"{where}: post-budget audit {row.get('audit_status')} {row.get('audit_verdict')}")
    for name in ("bh", "m2"):
        fin = (branches.get(name) or {}).get("cfinal")
        if not fin:
            continue
        if fin.get("launched"):
            if fin.get("status") != "completed" or fin.get("audit_ok") is not True:
                problems.append(f"{name} conditional final: {fin.get('status')} audit {fin.get('audit_ok')}")
        elif fin.get("status") == "insufficient_time":
            continue
        elif fin.get("status") == "refused" and fin.get("fallback") == "stock final on S":
            continue
        else:
            problems.append(f"{name} conditional final ended {fin.get('status')!r} without the stock fallback")
    return problems


def reading(rec, attribution):
    """What one valid cell may report: fork, decision, routes, finals, credits, wall and calls by kind (separate)."""
    sib, pair, branches = rec.get("sibling") or {}, rec.get("pair") or {}, rec.get("branches") or {}
    premise_ids = {row.get("run_id") for b in branches.values() for row in (b.get("premise_runs") or {}).values()
                   if row.get("run_id")}
    calls = {}
    for r in (attribution or {}).get("runs") or []:
        if r.get("run_id") in premise_ids:
            kind = "premise_h_query_2"
        elif r.get("kind") == "final":
            kind = "conditional_final_8" if str(r.get("stage", "")).startswith("cfinal-") else "stock_final_8"
        elif r.get("kind") == "screen":
            kind = "screen_8"
        else:
            kind = "other_stock_2"
        row = calls.setdefault(kind, {"count": 0, "elapsed_seconds": 0.0})
        row["count"] += 1
        row["elapsed_seconds"] += float(r.get("elapsed_seconds") or 0.0)
    routes = {n: {cid: {k: row.get(k) for k in ("status", "verdict", "audit_verdict", "native", "dispatch_t", "end_t",
                                                 "run_id")}
                  for cid, row in ((branches.get(n) or {}).get("premise_runs") or {}).items()} for n in ("bh", "m2")}
    finals = {n: {"conditional": {k: b["cfinal"].get(k) for k in ("status", "launched", "fallback", "prove_limit_seconds",
                                                                   "dispatch_t", "end_t", "within_budget", "audit_ok")}
                  if b.get("cfinal") else None,
                  "stock": {k: (b.get("final") or {}).get(k) for k in ("status", "launched", "prove_limit_seconds",
                                                                        "audit_ok")}}
              for n, b in branches.items()}
    return {"fork": pair.get("classification") == "paired_conditional", "classification": pair.get("classification"),
            "sibling": {k: sib.get(k) for k in ("status", "run", "pending", "s_certified", "admissible", "excluded",
                                                "select_wall", "treated", "attribution")},
            "exercised": bool(sib.get("treated")) and all(routes[n] for n in routes) and all(
                row.get("status") == "completed" for n in routes for row in routes[n].values()),
            "routes": routes, "finals": finals, "credited": {n: b.get("credited") for n, b in branches.items()},
            "targets": rec.get("targets"), "wall": rec.get("wall"), "calls": calls}
