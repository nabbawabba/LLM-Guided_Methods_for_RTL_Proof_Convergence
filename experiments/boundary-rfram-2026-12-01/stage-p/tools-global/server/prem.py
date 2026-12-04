#!/usr/bin/env python3
"""fresh-sibling server tool (DESIGN.md): certified sibling facts as premises of a naturally pending H, on BOTH routes.

Run from the deployed worktree (cd $FP/<deploy worktree> && source cadencerc; PYTHONPATH=.:src python3 -B $T/prem.py ...).
Common arguments are the stock branch-final ones (--ws --case --server-cell --driving --branch, --expect ... |
--expect-none, [--expect-child ...]) naming the certified set S exactly as the stock final derives it, plus --run root|child.

  select       zero Jasper, once at the decision: S re-derived by the unchanged switch-aware CFinal (every certificate
               through serv_global.verify_certificate), then each S member checked as a premise (fs_pure.admissibility:
               independent direct_global proof with no assume, proven, identity expression, serv.init, original 5E, same
               job, native goal_scope, nothing inside the cut instance, single-frame, not a pending H). Writes
               <cell>/premises.json (exclusive): admissible premises named civ_sp_<i>, exclusions with reasons.
  bh  / bh-audit      ONE native call: the stock long direct script for H at --seconds A with ONLY the premise assumes
               inserted before the H assert -> <cell>/sib-long-<run>-<id>/. Checks: longh.check's checks with the roster
               5E + premises; verdict proved_under_premises / pending_long / refuted_global.
  m2  / m2-audit      ONE native call: stock native.consumer_script(goal, seconds=A) for the production-eligible goal
               (native.helper_goal) with ONLY the premise assumes inserted before the assumption-roster emit (after the
               cut: assumed, never asserted), launched by native.run_phase(budget=consumer_budget(A)); re-read by
               native.retained_run under that budget; cut, hierarchy, module, roster 5E + premises, policy, goal
               readback; verdict proved_cut_under_premises / pending / abstract_cex_under_premises. No record.json is
               written, so no stock modular certificate can ever be formed from it.
  final / final-audit ONE native call: the connected original final over the stock certified set S (CFinal, every
               certificate re-verified) plus the conditionally certified H in gate order, -> <cell>/cfinal-<branch>/.
               Launched (and audited) only if every named H's conditional certificate re-derives now from disk
               (premises re-selected and equal to premises.json; the H query re-rendered byte for byte and re-checked).
Every verb re-derives from live evidence; nothing is read as a verdict from a summary. Exit 0 completed, 2 refused.
"""
import argparse
import json
from pathlib import Path
import sys

sys.dont_write_bytecode = True
_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(_DIR))
import fs_pure as fsp  # noqa: E402
import lcfs  # noqa: E402  (area, deployed pin, switch-aware read_pin)
import bgfc  # noqa: E402  (installs the switch-aware CFinal as b2_final.B2Final)

b2_final = bgfc.b2_final
longc = lcfs.longc
longh, fr = longc.longh, longc.fr
fsv = longh.fsv
PREMISES = "premises.json"


def ns_final(a, mode):
    return argparse.Namespace(mode=mode, ws=a.ws, case=a.case, server_cell=a.server_cell, driving=a.driving,
                              branch=a.branch, remaining=a.remaining, reserve=a.reserve, modular=[], long=[],
                              expect_child=a.expect_child, child_long=[], child_modular=[], expect=a.expect,
                              expect_none=a.expect_none)


def ns_long(a, cid, seconds, mode):
    return argparse.Namespace(mode=mode, ws=a.ws, case=a.case, server_cell=a.server_cell, driving=a.driving,
                              run=a.run, candidate=cid, seconds=seconds)


# --- premises ---------------------------------------------------------------------------------------------------

def derive_premises(a, candidates):
    """S by the stock final derivation, then the premise checks. Pure function of live evidence."""
    f = b2_final.B2Final(ns_final(a, "plan"))
    if a.run == "child" and f.expect_child is None:
        f.expect_child = []
    f.imports()
    f.originals()
    sg, native, h, cti = fr.sg, fr.native, fr.h, fr.cti
    job, ws, api = f.job, f.workspace, f.api
    boundary = native.boundary_of(job)
    cell = Path(a.server_cell).resolve()
    run_dir = cell / a.run
    cands = {}
    for cid in candidates:
        helper, rev = longh.natural_pending(sg, job, ws, run_dir, cid, api)
        cands[cid] = helper["expression"]
    admissible, excluded = [], []
    for p in f.report["original"]["certificates"]:
        gr = cell / ("child" if p.get("batch") == "child" else "root")
        rv = sg.revalidate_helper(job, ws, str(gr), p["candidate_id"], api)
        d = rv["direct"] or {}
        dscript = (gr / f"h-proof-{p['candidate_id']}" / "script.tcl").read_text()
        refs = list(native.hreq.referenced_bases(p["expression"]))
        try:
            h.goal_scope(refs, boundary)
            scope_ok = True
        except Exception:                                  # noqa: BLE001  (a refusal is a reason, never repaired)
            scope_ok = False
        row = {"candidate_id": p["candidate_id"], "kind": p.get("kind"), "expression": p["expression"],
               "identity_expression": rv["identity"].get("expression"), "referenced": refs,
               "context": rv["identity"].get("context"), "direct_script": dscript, "direct_verdict": d.get("verdict"),
               "direct_status": [r.get("status") for r in d.get("native_events") or []]}
        why = fsp.admissibility(row, cands, boundary.instance, scope_ok, list(h.ASSUMPTIONS), str(Path(job).resolve()))
        if rv["helper_key"] != p.get("helper_key"):
            why.append("helper key differs from the certified provenance")
        keep = {"candidate_id": p["candidate_id"], "batch": p.get("batch") or "root", "helper_key": rv["helper_key"],
                "expression": p["expression"], "expression_sha256": fsp.sha(p["expression"].encode()),
                "direct_run_id": d.get("run_id"), "final_assume": p.get("assume")}
        (excluded if why else admissible).append(dict(keep, reasons=why) if why else keep)
    for i, p in enumerate(admissible, 1):
        p["assume"] = f"{fsp.PREMISE}{i}"
    return {"candidates": [{"candidate_id": c, "expression_sha256": fsp.sha(e.encode())} for c, e in cands.items()],
            "admissible": admissible, "excluded": excluded,
            "s_certified": [p["candidate_id"] for p in f.report["original"]["certificates"]],
            "status": "selected" if admissible else "no_admissible_premise"}


def bound_premises(a):
    """premises.json re-derived now from live evidence; refused unless equal."""
    path = Path(a.server_cell) / PREMISES
    saved = json.loads(path.read_bytes())
    again = derive_premises(a, [c["candidate_id"] for c in saved["derived"]["candidates"]])   # Stage P fix
    if again != saved["derived"]:
        raise fr.Refused("premises", "premises.json no longer re-derives from the live evidence")
    if not again["admissible"]:
        raise fr.Refused("premises", "no admissible premise")
    return again


# --- BH: the connected direct H proof under the premises ------------------------------------------------------------

class SibLong(longc.LongRun):
    def __init__(self, args, premises):
        super().__init__(args)
        self.premises = premises
        self.out = self.server_cell / f"sib-long-{self.run}-{self.cid}"
        self.report.update(diagnostic="fresh-sibling BH: direct H proof under certified premises", out=str(self.out),
                           premises=[p["assume"] for p in premises])

    def render(self, seconds):
        _, script, _ = longh.long_script(fr.sg, self.job, self.helper, self.root, seconds)
        return fsp.insert_premises(script, fsp.premise_lines(self.premises), "assert")

    def check(self, stage, seconds):
        sg, cti, h, native = fr.sg, fr.cti, fr.h, fr.native
        result, manifest = cti.reread(stage)
        problems = []
        if (manifest.get("run_id") != result.get("run_id") or manifest.get("label") != self.label
                or Path(str(manifest.get("script", ""))).resolve() != (Path(stage) / "script.tcl").resolve()
                or manifest.get("script_sha256") != fr.digest(self.script) or manifest.get("engine_jobs") != 2
                or float(manifest.get("watchdog_seconds", -1)) != float(seconds + longh.WATCHDOG_MARGIN)):
            problems.append("run manifest is not bound to this script, label, jobs 2 and watchdog")
        events = result.get("events") or []
        for name, fn in (("serv_context", lambda: fr.serv_helper.check_native(result, native.descriptor(), "global")),
                         ("rosters", lambda: h.check_rosters(events, "connected"))):
            try:
                fn()
            except (OSError, ValueError, KeyError) as exc:
                problems.append(f"{name}: {exc}")
        if not native.policy_ok(result, "consumer", seconds):
            problems.append(f"native proof policy is not one consumer record at {seconds} s")
        if native.jasper_version(result) != self.version:
            problems.append("Jasper version differs from P0")
        problems += cti.roster_problems(events, list(h.TARGETS.values()) + [cti.embedded(self.helper["assert"])],
                                        list(h.ASSUMPTIONS) + [cti.embedded(p["assume"]) for p in self.premises])
        rows = cti.property_rows(events, sg.PROOF_KIND, (self.helper["assert"], cti.embedded(self.helper["assert"])))
        status, _ = cti.native_status(rows)
        verdict = "error" if problems else {"proven": "proved_under_premises", "refuted": "refuted_global",
                                            "pending": "pending_long"}.get(status, "error")
        return {"verdict": verdict, "problems": problems, "run_id": result.get("run_id"), "seconds": seconds,
                "native": {k: (rows[0] if rows else {}).get(k) for k in ("status", "engine", "time", "min_length")}}

    def run_or_audit(self, mode, seconds):
        before, made_out = None, False
        try:
            if mode == "run":
                if not (isinstance(seconds, int) and longh.MIN_SECONDS <= seconds <= longh.MAX_SECONDS):
                    raise fr.Refused("limit", "--seconds out of range")
                if self.out.exists():
                    raise fr.Refused("output", "this H already has a premise proof in this cell; it runs once")
                self.out.mkdir()
                made_out = True
            elif not (self.out / "solve" / "call.json").is_file():
                raise fr.Refused("audit", "no retained premise proof")
            self.imports()
            before = {"cell": fr.tree_digest(self.cell), "runs": []}
            self.prepare()
            before["runs"] = [fr.tree_digest(d, True) for d in self.run_dirs]
            stage = self.out / "solve"
            if mode == "audit":
                limits = fr.sg.PROVE_LIMIT.findall((stage / "script.tcl").read_text())
                if len(limits) != 1:
                    raise fr.Refused("audit", f"retained limit lines {limits}")
                seconds = int(limits[0])
            fr.SECONDS = seconds
            self.a.watchdog = float(seconds + longh.WATCHDOG_MARGIN)
            self.script = self.render(seconds)
            self.label = fr.sg.label(self.job, f"sib_long_h_proof_{self.helper['query']}")
            if mode == "run":
                self.launch()
            elif (stage / "script.tcl").read_bytes() != self.script:
                raise fr.Refused("audit", "retained premise proof script differs from the re-render")
            self.report.update(self.check(stage, seconds), status="completed" if mode == "run" else "audit_ok")
        except fr.Refused as exc:
            self.report["status"], self.report["refusal"] = "refused", {"where": exc.where, "reason": exc.reason}
        except Exception as exc:                           # noqa: BLE001
            self.report["status"] = "refused"
            self.report["refusal"] = {"where": "exception", "reason": f"{type(exc).__name__}: {exc}"}
        finally:
            self.close(before)
            if made_out:
                with (self.out / "result.json").open("x") as fh:
                    fh.write(json.dumps(self.report, indent=2, sort_keys=True, default=str) + "\n")
        return self.report


# --- M2: the cut Q=H query under the premises -------------------------------------------------------------------

def m2_context(a, cid, premises):
    ctx = SibLong(ns_long(a, cid, None, "audit"), premises)      # pins, imports, job, workspace, natural pending H
    ctx.imports()
    ctx.prepare()
    sg, native = fr.sg, fr.native
    rev = sg.revalidate_helper(ctx.job, ctx.workspace, str(ctx.root), cid, ctx.api)
    binding = {"candidate_id": cid, "global_run_dir": str(ctx.root), "helper_key": rev["helper_key"]}
    goal, identity = native.helper_goal(ctx.job, ctx.workspace, binding)      # production eligibility, unchanged
    return ctx, goal, identity, native.boundary_of(ctx.job)


def m2_script(ctx, goal, boundary, seconds):
    base = fr.native.consumer_script(ctx.job, boundary, [], goal, [], seconds)
    return fsp.insert_premises(base, fsp.premise_lines(ctx.premises), "assumes")


def m2_check(ctx, goal, boundary, phase, call, script, budget):
    native, h = fr.native, fr.h
    result, manifest = native.retained_run(ctx.job, phase, "consumer", ctx.workspace, call, script, budget)
    events, problems = result["events"], []
    for name, fn in (("serv_context", lambda: fr.serv_helper.check_native(result, native.descriptor(), "hierarchy_consumer")),
                     ("cut", lambda: h.check_cut(events, boundary)), ("hierarchy", lambda: h.check_hierarchy(events))):
        try:
            fn()
        except (OSError, ValueError, KeyError) as exc:
            problems.append(f"{name}: {exc}")
    if not native.module_identity(events, boundary)["ok"]:
        problems.append("module readback")
    assumes = [e for e in events if e.get("event") == "h_assumes"]
    expected = sorted(list(h.ASSUMPTIONS) + [f"{native.NATIVE_TASK}::{p['assume']}" for p in ctx.premises])
    if len(assumes) != 1 or sorted(assumes[0].get("assumes", "").split()) != expected:
        problems.append("assumption roster after the cut is not 5E + premises")
    if not native.policy_ok(result, "consumer", budget=budget):
        problems.append("native proof policy is not this phase's budget")
    rendered = [e.get("properties") for e in events if e.get("event") == "h_goal"]
    ok_goal = len(rendered) == 1 and rendered[0] in h.goal_names(goal)
    if not ok_goal:
        problems.append(f"goal readback {rendered!r}")
    event = native.target_events(result, "abstract_consumer").get(rendered[0] if ok_goal else h.goal_property(goal))
    cls = native.experiments.classify(event) if event else "missing"
    verdict = "error" if problems else {"proven": "proved_cut_under_premises",
                                        "refuted": "abstract_cex_under_premises"}.get(cls, "pending")
    return {"verdict": verdict, "problems": problems, "run_id": result.get("run_id"), "phase": str(phase),
            "native": {k: (event or {}).get(k) for k in ("status", "engine", "time", "min_length")}}


def m2_pointer(a, cid):
    return Path(a.server_cell) / f"sib-m2-{a.run}-{cid}.json"


def m2_run(a, premises):
    cid = a.candidate[0]
    if m2_pointer(a, cid).exists():
        raise fr.Refused("output", "this H already has a premise cut query in this cell; it runs once")
    if not (isinstance(a.seconds, int) and 61 <= a.seconds <= 300):
        raise fr.Refused("limit", "--seconds must be a phase-bound first-query limit 61..300")
    ctx, goal, identity, boundary = m2_context(a, cid, premises)
    native = fr.native
    budget = native.consumer_budget(a.seconds)
    script = m2_script(ctx, goal, boundary, a.seconds)
    phase, result, call = native.run_phase(ctx.job, "consumer", script, "sibling_premise_q_eq_h", ctx.workspace,
                                           budget=budget)
    pointer = {"phase": str(phase), "call": call, "seconds": a.seconds, "script_sha256": fsp.sha(script),
               "goal": goal, "premises": [p["assume"] for p in premises],
               "label": "conditional cut certificate input (NOT a stock modular certificate; no record.json)"}
    with m2_pointer(a, cid).open("x") as fh:
        fh.write(json.dumps(pointer, indent=1, sort_keys=True, default=str) + "\n")
    (Path(phase) / "sib-record.json").write_text(json.dumps(pointer, indent=1, sort_keys=True, default=str) + "\n")
    return m2_check(ctx, goal, boundary, phase, call, script, budget)


def m2_audit(a, cid, premises):
    pointer = json.loads(m2_pointer(a, cid).read_bytes())
    ctx, goal, identity, boundary = m2_context(a, cid, premises)
    if goal != pointer["goal"]:
        raise fr.Refused("m2", "the goal no longer re-derives")
    seconds = pointer["seconds"]
    script = m2_script(ctx, goal, boundary, seconds)
    if (Path(pointer["phase"]) / "script.tcl").read_bytes() != script or fsp.sha(script) != pointer["script_sha256"]:
        raise fr.Refused("m2", "retained premise cut script differs from the re-render")
    return m2_check(ctx, goal, boundary, pointer["phase"], pointer["call"], script, fr.native.consumer_budget(seconds))


# --- the conditional certificate and the connected final ----------------------------------------------------------

OK = {"bh": "proved_under_premises", "m2": "proved_cut_under_premises"}


def conditional(a, route, cid):
    """The H's conditional certificate, re-derived from disk now (premises included)."""
    premises = bound_premises(a)["admissible"]
    if route == "bh":
        got = SibLong(ns_long(a, cid, None, "audit"), premises).run_or_audit("audit", None)
    else:
        got = dict(m2_audit(a, cid, premises), status="audit_ok")
    ok = got.get("status") == "audit_ok" and got.get("verdict") == OK[route] and not got.get("problems")
    return {"ok": ok, "route": route, "verdict": got.get("verdict"), "run_id": got.get("run_id"),
            "problems": got.get("problems"), "refusal": got.get("refusal"), "premises": [p["assume"] for p in premises]}


class SibFinal(b2_final.B2Final):
    def __init__(self, args):
        super().__init__(args)
        self.cids, self.run_kind, self.fs_args = list(args.candidate), args.run, args
        if self.run_kind == "child" and self.expect_child is None:
            self.expect_child = []
        self.out = self.server_cell / f"cfinal-{self.branch}"
        self.report.update(diagnostic=f"fresh-sibling {self.branch} connected final under S + conditionally certified H",
                           out=str(self.out), conditional_candidates=self.cids)

    def originals(self):
        super().originals()                                        # stock S, certificates re-verified
        cond = {c: conditional(self.fs_args, self.branch, c) for c in self.cids}
        self.report["conditional"] = cond
        if not self.cids or not all(v["ok"] for v in cond.values()):
            raise fr.Refused("conditional", f"a conditional certificate does not re-derive: {cond}")
        sg = fr.sg
        prov = self.report["original"]["certificates"]
        run_dir = self.root if self.run_kind == "root" else self.child
        entries = {}
        for c in self.cids:
            helper, rev = longh.natural_pending(sg, self.job, self.workspace, run_dir, c, self.api)
            entries[c] = {"candidate_id": c, "kind": f"conditional_{self.branch}", "helper_key": rev["helper_key"],
                          "expression": helper["expression"], "conditional_run_id": cond[c]["run_id"]}
        try:
            if self.run_kind == "root":
                order = (self.report.get("gate") or {}).get("order") or []
                have = {p["candidate_id"]: p for p in prov}
                chosen = fsp.place(order, have, self.cids, sg.MAX_HELPERS)
                rows = [dict(dict(have, **entries)[c], assume=f"civ_gh_cert_{i}") for i, c in enumerate(chosen, 1)]
            else:
                base = [p for p in prov if p.get("batch") != "child"]
                have = {p["candidate_id"]: p for p in prov if p.get("batch") == "child"}
                order = (self.report.get("child") or {}).get("order") or []
                chosen = fsp.place(order, have, self.cids, sg.MAX_HELPERS)
                rows = base + [dict(dict(have, **entries)[c], batch="child", assume=f"civ_gh_cert_{i}")
                               for i, c in enumerate(chosen, len(base) + 1)]
        except ValueError as exc:
            raise fr.Refused("conditional", str(exc))
        self.report["original"].update(certificates=rows, condition="certified+conditional")
        self.helpers = [{"assume": p["assume"], "expression": p["expression"], "helper_key": p["helper_key"],
                         "kind": p["kind"]} for p in rows]
        if len({x["helper_key"] for x in self.helpers}) != len(self.helpers):
            raise fr.Refused("conditional", "a helper identity appears twice")


# --- CLI --------------------------------------------------------------------------------------------------------

def parser():
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("verb", choices=("select", "bh", "bh-audit", "m2", "m2-audit", "final", "final-audit"))
    for name in ("--ws", "--case", "--server-cell", "--driving"):
        p.add_argument(name, required=True)
    p.add_argument("--branch", default="bh", choices=("bh", "m2"))
    p.add_argument("--run", required=True, choices=("root", "child"))
    p.add_argument("--candidate", action="append", default=[])
    p.add_argument("--seconds", type=int)
    p.add_argument("--remaining", type=float)
    p.add_argument("--reserve", type=float, default=fsv.RESERVE_SECONDS)
    p.add_argument("--expect-child", action="append")
    p.add_argument("--dry", action="store_true", help="select/bh/m2: derive premises without reading or writing "
                                                      "premises.json (zero-write rehearsal)")
    p.add_argument("--render-only", action="store_true", help="bh/m2 with --dry: print the rendered script; no launch")
    p.add_argument("--rehearsal-area", help="with --dry only: the area of an archived cell (process-local, no write)")
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--expect", action="append", default=[])
    g.add_argument("--expect-none", action="store_true")
    return p


def main(argv=None):
    a = parser().parse_args(argv)
    if not a.candidate:
        raise SystemExit("--candidate is required")
    if a.verb in ("bh", "bh-audit", "m2", "m2-audit") and len(a.candidate) != 1:
        raise SystemExit("one --candidate per H query")
    out = {"verb": a.verb, "candidates": a.candidate, "run": a.run}
    if (a.render_only or a.rehearsal_area) and not a.dry:
        raise SystemExit("--render-only and --rehearsal-area need --dry (zero-write rehearsal only)")
    if a.dry and (a.verb not in ("select", "bh", "m2") or (a.verb != "select" and not a.render_only)):
        raise SystemExit("--dry is for select, or bh/m2 with --render-only")
    if a.rehearsal_area:
        longc.AREA = longh.AREA = fsv.AREA = a.rehearsal_area      # this process only; nothing is written
    try:
        if a.dry:
            derived = derive_premises(a, a.candidate)
            out.update(derived, status="dry", note="zero-write rehearsal: nothing read from or written to the cell")
            if a.verb != "select":
                if not derived["admissible"]:
                    raise fr.Refused("premises", "no admissible premise")
                cid = a.candidate[0]
                if a.verb == "bh":
                    s = SibLong(ns_long(a, cid, a.seconds, "audit"), derived["admissible"])
                    s.imports()
                    s.prepare()
                    script = s.render(a.seconds)
                else:
                    ctx, goal, identity, boundary = m2_context(a, cid, derived["admissible"])
                    script = m2_script(ctx, goal, boundary, a.seconds)
                out.update(script_sha256=fsp.sha(script), script=script.decode())
        elif a.verb == "select":
            path = Path(a.server_cell) / PREMISES
            if path.exists():
                raise fr.Refused("output", "premises.json exists; the decision is taken once")
            derived = derive_premises(a, a.candidate)
            with path.open("x") as fh:
                fh.write(json.dumps({"derived": derived, "args": {"expect": a.expect, "expect_none": a.expect_none,
                                                                  "expect_child": a.expect_child, "run": a.run}},
                                    indent=1, sort_keys=True) + "\n")
            out.update(derived, status=derived["status"])
        elif a.verb in ("bh", "bh-audit"):
            premises = bound_premises(a)["admissible"]
            got = SibLong(ns_long(a, a.candidate[0], a.seconds, "run" if a.verb == "bh" else "audit"),
                          premises).run_or_audit("run" if a.verb == "bh" else "audit", a.seconds)
            out.update(got)
        elif a.verb == "m2":
            premises = bound_premises(a)["admissible"]
            out.update(m2_run(a, premises), status="completed")
        elif a.verb == "m2-audit":
            premises = bound_premises(a)["admissible"]
            out.update(m2_audit(a, a.candidate[0], premises), status="audit_ok")
        else:
            a.mode = "run" if a.verb == "final" else "audit"
            if a.mode == "run" and a.remaining is None:
                raise fr.Refused("final", "--remaining is required")
            a_final = ns_final(a, a.mode)
            a_final.candidate, a_final.run = a.candidate, a.run
            a_final.seconds = a.seconds
            buf_code = SibFinal(a_final).execute()          # FinalSolve prints its own report; exit code relayed
            return buf_code
    except fr.Refused as exc:
        out.update(status="refused", refusal={"where": exc.where, "reason": exc.reason})
    except Exception as exc:                               # noqa: BLE001  (fail closed, cited)
        out.update(status="refused", refusal={"where": "exception", "reason": f"{type(exc).__name__}: {exc}"})
    print(json.dumps(out, indent=2, sort_keys=True, default=str))
    return 0 if out.get("status") not in ("refused",) else 2


if __name__ == "__main__":
    raise SystemExit(main())
