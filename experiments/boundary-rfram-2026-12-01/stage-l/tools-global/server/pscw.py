#!/usr/bin/env python3
"""Stage L copy of the Stage I pscw.py: the final verbs apply sicap (cap 1800 s, i.e. the full remaining clock) and, for
the `final` verb, detstamp (per-target determination stamps, read-only sidecar). Widths unchanged (H verbs 2; final verbs 8 + readback).

prospective-siblings server entry (../README.md): the accepted fresh-sibling prem.py, UNCHANGED, on the combined
resource profile. Run from the configured clean worktree:

  cd <fp>/<worktree> && source <fp>/cadencerc; PYTHONPATH=.:src python3 -B <tools>/pscw.py <prem verb> <prem args>
  ... pscw.py probe --ws <fp> --mode h|final        zero Jasper: the bindings and the native API prem.py calls

prem.py takes its area and pin from a module named `lcfs` (in fresh-sibling: d5e95b2 from its deploy.json). Here that
name is bound, in this process only, to the portable bundle's unchanged lcpc (area and the 0edcca7 pin from the staged
portable.json). No lcfs.py, bgfs.py or deploy.json may sit beside this file, so no other pin can be loaded.
Width by verb, exactly the combined profile with loaded premises:
  select, bh, bh-audit, m2, m2-audit   2   generated fixed_retry at its checked defaults (FINAL_JOBS 2, no readback);
                                           the cut query is the native consumer phase at its own width (2)
  final, final-audit                   8   FINAL_JOBS 8 and the runner width readback (bgcw8.py's two settings)
"""
import hashlib
import inspect
import json
from pathlib import Path
import sys

sys.dont_write_bytecode = True
_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(_DIR))
H_VERBS = ("select", "bh", "bh-audit", "m2", "m2-audit")
FINAL_VERBS = ("final", "final-audit")
FINAL_WIDTH, SCREEN_WIDTH, OTHER_WIDTH = 8, 8, 2
FOREIGN = ("lcfs.py", "bgfs.py", "deploy.json")


def bind(verb):
    """lcpc (area, pin) -> width for this verb -> prem.py with `lcfs` = lcpc. Refuses any other binding."""
    if verb not in H_VERBS + FINAL_VERBS:
        raise SystemExit(f"verb must be one of {H_VERBS + FINAL_VERBS} or probe")
    foreign = [n for n in FOREIGN if (_DIR / n).exists()]
    if foreign:
        raise SystemExit(f"{foreign} beside pscw.py: another lane's pin binding; stage into a fresh tools directory")
    if any(m in sys.modules for m in ("lcfs", "prem", "bgfc")):
        raise SystemExit("prem.py is already bound in this process")
    import lcpc
    fr = lcpc.longc.fr
    if getattr(fr, "FINAL_JOBS", None) != OTHER_WIDTH or getattr(fr, "WIDTH_READBACK", None) is not False:
        raise SystemExit("fixed_retry.py is not the generated fresh-width copy at its defaults")
    if lcpc.CONFIG["h_proof_jobs"] != SCREEN_WIDTH:
        raise SystemExit(f"portable.json declares h_proof_jobs {lcpc.CONFIG['h_proof_jobs']}, not {SCREEN_WIDTH}")
    if verb in FINAL_VERBS:
        fr.FINAL_JOBS, fr.WIDTH_READBACK = FINAL_WIDTH, True
    sys.modules["lcfs"] = lcpc
    import prem
    if prem.longc is not lcpc.longc or prem.fr is not fr or prem.b2_final.fr is not fr:
        raise SystemExit("prem.py is not bound to the portable lcpc and the generated fixed_retry")
    if verb in FINAL_VERBS:                        # Stage I: the conditional final shares the 600 s cap
        import sicap
        sicap.apply()
    return lcpc, prem, fr


def probe(argv):
    mode = argv[argv.index("--mode") + 1] if "--mode" in argv[:-1] else None
    if mode not in ("h", "final") or "--ws" not in argv:
        raise SystemExit("probe --ws <fp> --mode h|final")
    lcpc, prem, fr = bind("final" if mode == "final" else "bh")
    lcpc.portcfg.guard_ws(lcpc.CONFIG, ["pscw.py"] + list(argv))
    import civ
    from civ import serv_global as sg, serv_hierarchy_native as native

    def params(f):
        return list(inspect.signature(f).parameters)
    api = {"consumer_budget": callable(getattr(native, "consumer_budget", None)),
           "run_phase_budget": "budget" in params(native.run_phase),
           "retained_run_arity_7": len(params(native.retained_run)) >= 7,
           "consumer_script_arity_6": len(params(native.consumer_script)) >= 6,
           "hreq_referenced_bases": callable(getattr(getattr(native, "hreq", None), "referenced_bases", None)),
           "experiments_classify": callable(getattr(getattr(native, "experiments", None), "classify", None))}
    api.update({n: callable(getattr(native, n, None)) for n in ("helper_goal", "boundary_of", "module_identity",
                                                                 "target_events", "policy_ok", "jasper_version")})
    api.update({n: callable(getattr(sg, n, None)) for n in ("revalidate_helper", "verify_certificate", "label")})
    worktree = (Path(lcpc.CONFIG["fp"]) / lcpc.CONFIG["worktree"]).resolve()
    out = {"mode": mode, "final_jobs": fr.FINAL_JOBS, "width_readback": fr.WIDTH_READBACK, "area": lcpc.longc.AREA,
           "config": dict(lcpc.CONFIG), "civ": str(Path(civ.__file__).resolve()), "api": api,
           "sha256": {n: hashlib.sha256((_DIR / n).read_bytes()).hexdigest()
                      for n in ("prem.py", "fs_pure.py", "pscw.py", "lcpc.py", "fixed_retry.py")}}
    want = (FINAL_WIDTH, True) if mode == "final" else (OTHER_WIDTH, False)
    import extend_solve as es
    import final_solve as fsv
    out["final_cap"] = [es.MAX_SECONDS, fsv.MAX_SECONDS]
    cap_want = [1800, 1800] if mode == "final" else [300, 300]
    problems = [f"api {k} missing" for k, ok in api.items() if not ok]
    if (fr.FINAL_JOBS, fr.WIDTH_READBACK) != want:
        problems.append(f"width {(fr.FINAL_JOBS, fr.WIDTH_READBACK)} != {want}")
    if out["final_cap"] != cap_want:
        problems.append(f"final cap {out['final_cap']} != {cap_want}")
    if not Path(civ.__file__).resolve().is_relative_to(worktree):
        problems.append("civ is not imported from the configured worktree")
    if lcpc.longc.AREA != lcpc.CONFIG["server_area"]:
        problems.append("the long-proof area is not the configured server area")
    out.update(problems=problems, ok=not problems)
    print(json.dumps(out, indent=1, sort_keys=True, default=str))
    return 0 if out["ok"] else 2


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv:
        raise SystemExit(__doc__)
    if argv[0] == "probe":
        return probe(argv[1:])
    lcpc, prem, fr = bind(argv[0])
    lcpc.portcfg.guard_ws(lcpc.CONFIG, ["pscw.py"] + argv)
    import detstamp                                # Stage L: stamps for the conditional final (`final` verb only)
    finish = detstamp.start(argv, "cfinal") if argv[0] == "final" else (lambda: None)
    try:
        return prem.main(argv)
    finally:
        finish()


if __name__ == "__main__":
    raise SystemExit(main())
