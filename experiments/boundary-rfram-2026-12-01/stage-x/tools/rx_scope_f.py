#!/usr/bin/env python3
"""Stage X amendment "feedback inputs": fresh BC / M1R cells of variant rcasf = rcas + feedback inputs. A
process-local wrapper around rx_scope.py, imported UNCHANGED (sha256 pinned below), which wraps rx_local.py
unchanged, which wraps Stage I's ri_local.py unchanged. Relative to an rx_scope rcas cell it changes exactly:

  1. pin: PIN_XF, commit aab12d1 on feat/rfram-if-divergence-20261202 (bd4bd94 + the opt-in `serv_bc_loop init
     --divergence-feedback-inputs`); detached worktree worktrees/rfram-stagex-aab12d1; local client
     stage-x/client-xf at the same commit;
  2. variant: rcasf = rca + " --scope-sources --divergence-feedback-inputs" on the init line;
  3. cell ids rx-<bc|m1r>-<case>-rcasf-<1|2>; same local areas and lanes as Stage X, same server area;
  4. the cell record also gets a `stage_xf` block (this wrapper / rx_scope sha256, pin, flag), and the `stage_xs`
     block names this pin.
Everything else is the rcas cell's: boundary rf_ram_if, --enable-hist, --max-c-rounds 1..4, engine jobs 8, clock
1800 / learn 1300 / final cap 1800 / reserve 25, final `cut` at 8, arms BC and M1R, model claude-opus-5-5 high, load
gate, credit rule, one cell per process.

  python3 -B rx_scope_f.py plan-check --variant rcasf --max-c-rounds N
  python3 -B rx_scope_f.py preflight --host eda-X --variant rcasf --max-c-rounds 4 [--cell rx-bc-add-rcasf-1 ...]
  python3 -B rx_scope_f.py run --label BC|M1R --case add --host eda-X --variant rcasf --max-c-rounds 4 [--draw 2]
"""
import hashlib
from pathlib import Path
import sys

TOOLS = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(TOOLS))
import rx_scope as rs  # noqa: E402

RX_SCOPE_SHA = "65a9a9f224b518ab06bd379d26cfd1cb188ef8061e0dac4b4d276eadcb0a601a"   # rx_scope.py as the rcas cells use it
PIN_XF = {"commit": "aab12d1162db8b6dc2f5cf0b805c8d7e1f595caa", "worktree": "worktrees/rfram-stagex-aab12d1",
          "tree": "92e0806a3198a7b5821145463031144e0fc91305", "base": "bd4bd942b1fd8ae52a4e78871f21c8967f10cb0b"}
CLIENT_XF = rs.rx.STAGE / "client-xf"
FEEDBACK_FLAG = " --divergence-feedback-inputs"
PROTOCOL = "boundary-rfram-2026-12-01/stage-x/PROTOCOL.md (Amendment: feedback inputs)"
ORIGINAL_PLAN_CHECK, SCOPE_DRIVER = rs.plan_check, rs.Driver


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest() if Path(path).is_file() else None


class Driver(SCOPE_DRIVER):
    def __init__(self, a, lc, label, width, driver):
        super().__init__(a, lc, label, width, driver)
        sx = self.record["stage_x"]
        sx["settings"] = sx["settings"].replace(
            "; scope sources: pin bd4bd94, init + --scope-sources",
            "; scope sources + feedback inputs: pin aab12d1, init + --scope-sources --divergence-feedback-inputs")
        self.record["stage_xs"]["pin"] = dict(PIN_XF)
        self.record["stage_xf"] = {
            "protocol": PROTOCOL, "wrapper_sha256": sha(__file__), "rx_scope_sha256": sha(rs.__file__),
            "pin": dict(PIN_XF), "variant": "rcasf", "base_variant": "rcas", "init_flags": rs.FLAG.strip()}


def plan_check():
    """rx_scope's plan-check on this binding, plus: the init line carries --divergence-feedback-inputs exactly once,
    right after --scope-sources; rx_scope unchanged."""
    out = ORIGINAL_PLAN_CHECK()
    n = rs.rx.SETTINGS["max_c_rounds"]
    for cell, r in out["cells"].items():
        ok = r["init"].endswith(rs.ORIGINAL_TAIL(n) + rs.FLAG) and r["init"].count(FEEDBACK_FLAG.strip()) == 1
        r["checks"]["init_ends_with_rca_tail_plus_scope_sources_and_feedback_inputs"] = ok
        if not ok:
            out["problems"].append(f"{cell}: init_ends_with_rca_tail_plus_scope_sources_and_feedback_inputs")
    xf = {"rx_scope_unchanged": sha(rs.__file__) == RX_SCOPE_SHA}
    out["stage_xf"] = dict(xf, pin=dict(PIN_XF), variant="rcasf")
    out["problems"] += [f"stage_xf: {k}" for k, ok in xf.items() if not ok]
    out["ok"] = out["ok"] and not out["problems"]
    return out


def main(argv=None):
    if sha(rs.__file__) != RX_SCOPE_SHA:
        raise SystemExit("rx_scope.py differs from the bytes this wrapper was checked against")
    # process-local rebinding of rx_scope's module globals (its functions read them at call time)
    rs.PIN_XS, rs.CLIENT_XS = dict(PIN_XF), CLIENT_XF
    rs.VARIANTS = {"rcasf": "rca"}
    rs.FLAG = " --scope-sources" + FEEDBACK_FLAG
    rs.PROTOCOL = PROTOCOL
    rs.Driver, rs.plan_check = Driver, plan_check
    return rs.main(argv)


if __name__ == "__main__":
    raise SystemExit(main())
