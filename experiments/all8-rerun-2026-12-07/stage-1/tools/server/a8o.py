#!/usr/bin/env python3
"""All-8 stage 1 (fix of 23:2x PST, December 7): bind the re-read of a root's own consumer runs to the root's declared
consumer width.

fixed_retry.Diagnostic.original_stage (the frozen generated copy, unchanged bytes) re-reads the root's P0 and retry
with serv_global.connected_checks(...) and no `jobs`, so cti.run_problems compares the manifest with the historical
2 and refuses every root initialised with --consumer-jobs 8 ("run manifest is not bound to this script, label and the
fixed budget"). Every final (bgcl8 -> final_solve / originals), the BH long continuation (longh.LongProof) and the
premise verbs (prem over fixed_retry) go through it.

bind(fr): inside original_stage only, `jobs` defaults to serv_global.run_c_jobs(self.root) (flow.json consumer_jobs),
exactly what the core's own consumer re-derivations pass since b5c2476. With a declared width the core also checks
the native width readback (cti.width_problems). Not weakened: a manifest at any other width still fails; a root
without the key (legacy, 2) is re-read exactly as before. Idempotent. Same rule as stage-3's bind_original_width.
"""

STATE = {}


def bind(fr):
    D = fr.Diagnostic
    if getattr(D, "_a8_original_width", False):
        return
    stock = D.original_stage

    def original_stage(self, stage, helpers):
        sg = fr.sg
        jobs = sg.run_c_jobs(self.root)
        STATE.setdefault("bound", []).append({"stage": stage, "jobs": jobs})
        if jobs is None:
            return stock(self, stage, helpers)
        base = sg.connected_checks

        def bound(result, manifest, script_path, run_label, seconds=None, jobs_=None):
            return base(result, manifest, script_path, run_label, seconds, jobs if jobs_ is None else jobs_)
        sg.connected_checks = bound
        try:
            return stock(self, stage, helpers)
        finally:
            sg.connected_checks = base
    D.original_stage, D._a8_original_width = original_stage, True
    STATE["installed"] = True
