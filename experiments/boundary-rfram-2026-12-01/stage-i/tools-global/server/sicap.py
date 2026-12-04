"""Stage I (../README.md): the connected-final prove-limit cap, 600 s instead of the frozen 300 s, in THIS process only.

The frozen server chain reads the cap from two module globals: extend_solve.MAX_SECONDS (limit_for: L = min(cap,
floor(remaining - elapsed - reserve))) and final_solve.MAX_SECONDS (copied from it at import; the audit's retained-limit
range 1..cap). Both are set together, after both modules are imported, and only if both still hold the frozen 300.
"""
FROZEN_CAP, STAGE_I_CAP = 300, 600


def apply(cap=STAGE_I_CAP):
    import extend_solve as es
    import final_solve as fsv
    if es.MAX_SECONDS != FROZEN_CAP or fsv.MAX_SECONDS != FROZEN_CAP or fsv.es is not es:
        raise SystemExit(f"final cap binding refused: extend_solve {es.MAX_SECONDS}, final_solve {fsv.MAX_SECONDS}")
    es.MAX_SECONDS = fsv.MAX_SECONDS = cap
    return cap
