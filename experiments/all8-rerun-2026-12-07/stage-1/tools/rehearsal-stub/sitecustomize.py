"""All-8 stage 1 REHEARSAL ONLY (a8_gr.py cells): replace serv_cti.provider_binding in this process by a labelled stub,
so a stored helper response (no model turn) passes the gate and every later re-derivation of it (final, audit). It is
on PYTHONPATH only in commands a8_gr.py's rehearsal cells send; no evaluation cell ever loads it."""
try:
    import civ.serv_cti as _a8_cti

    def _a8_rehearsal_binding(artifacts, request_bytes, response_bytes, declared):
        return {"artifacts": "rehearsal: stored response, no model turn", "declared": dict(declared),
                "model": "rehearsal-no-model", "artifact_sha256": None}
    _a8_cti.provider_binding = _a8_rehearsal_binding
except Exception:   # not in the worktree (no civ on the path): nothing to stub
    pass
