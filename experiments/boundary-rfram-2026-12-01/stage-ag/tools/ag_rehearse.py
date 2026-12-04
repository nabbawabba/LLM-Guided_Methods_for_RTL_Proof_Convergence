#!/usr/bin/env python3
"""Stage AG rehearsal: NO MODEL CALL. Not evidence for any arm; it checks the controller, the server option, the
multi-level final and the extension audit end to end through real Jasper on stored inputs.

The global cell agr-g-<case>-90 is the Stage AG cell exactly (ag_g.bind_ag: same pin bd91ea3, same tools, same cap 4,
clock 1800 / 1300 / 25, widths), in its own roots (stage-ag/rehearsal/tools-global) and server area
(artifacts/boundary-rfram-20261201/stage-ag/rehearsal/global/), with two process-local changes:
  * model    launch_cell.Cell.model_turn (the bottom of the chain, the one that runs the measured provider) is
             replaced by a replay: the H turn h<n> answers with the STORED candidate response of an earlier fresh
             cell (SCHEDULE below; no entry = an empty batch). Its provider artifacts are SYNTHETIC: a copy of a stored
             real turn's artifact directory with this request's bytes, the replayed response, this cell's session id
             and mode written in, and prompt.txt replaced by a rehearsal label. They pass the gate's provider binding
             (checked locally before they are returned). Everything above the replay (session rules, request, gate,
             proofs, retries, batches) is the real code;
  * final    the shared/BH final is given at most FINAL_REMAINING seconds of remaining clock (prove limit about 125 s)
             instead of the full remaining clock.

  python3 -B ag_rehearse.py <stage|preflight|run|attrib|report> --root xori-90|xori-91|xori-92|xori-93|bge-94|bge-95 [--host eda-N]
"""
import json
from pathlib import Path
import shutil
import sys
import time

HERE = Path(__file__).resolve().parent
STAGE = HERE.parent
L = STAGE.parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(HERE))
import ag_g  # noqa: E402

REH = STAGE / "rehearsal"
GT = REH / "tools-global"
AREA_PREFIX = "artifacts/boundary-rfram-20261201/stage-ag/rehearsal/global/"
CASES, DRAWS, TAG = ("xori", "bge"), (90, 91, 92, 93, 94, 95), "agr-g-"
FINAL_REMAINING = 150.0
AE5 = L / "stage-ae" / "tools-global" / "roots" / "xori-5" / "client" / "cells" / "ae-g-xori-5"
RP = L / "stage-p" / "tools-global" / "roots"
SCHEDULES = {                                 # root -> label -> stored response of an earlier fresh xori cell (read only)
    "xori-90": {                              # stock path: batch 1, stock child, then later batches if still pending
        "h": AE5 / "h-response.json",         # ae-g-xori-5 batch 1 (h_retire_cnt_reset certified there)
        "h2": AE5 / "h2-response.json",       # ae-g-xori-5 child (h_no_spurious_irq, h_cnt_rf_handshake)
        "h3": RP / "xori-2" / "client" / "cells" / "rp-g-xori-2" / "h2-response.json",
        "h4": RP / "xori-4" / "client" / "cells" / "rp-g-xori-4" / "h2-response.json",
    },
    "xori-91": {                              # empty batch 1 -> P0-basis batch 2 (ag2) -> level batches 3, 4
        "h2": AE5 / "h-response.json",
        "h3": AE5 / "h2-response.json",
        "h4": RP / "xori-2" / "client" / "cells" / "rp-g-xori-2" / "h2-response.json",
    },
    "xori-92": {                              # productive root and child (rp-g-xori-2), then level batches 3, 4
        "h": RP / "xori-2" / "client" / "cells" / "rp-g-xori-2" / "h-response.json",
        "h2": RP / "xori-2" / "client" / "cells" / "rp-g-xori-2" / "h2-response.json",
        "h3": AE5 / "h-response.json",
        "h4": AE5 / "h2-response.json",
    },
    "xori-93": {                              # weaker root and child (rp-g-xori-4: RD only in its 880 s final)
        "h": RP / "xori-4" / "client" / "cells" / "rp-g-xori-4" / "h-response.json",
        "h2": RP / "xori-4" / "client" / "cells" / "rp-g-xori-4" / "h2-response.json",
        "h3": RP / "xori-2" / "client" / "cells" / "rp-g-xori-2" / "h-response.json",
        "h4": AE5 / "h2-response.json",
    },
    "bge-94": {                               # BGE (never proved by any method): retries stay pending -> levels 3, 4
        "h": RP / "bge-1" / "client" / "cells" / "rp-g-bge-1" / "h-response.json",
        "h2": RP / "bge-1" / "client" / "cells" / "rp-g-bge-1" / "h2-response.json",
        "h3": RP / "bge-2" / "client" / "cells" / "rp-g-bge-2" / "h-response.json",
        "h4": RP / "bge-2" / "client" / "cells" / "rp-g-bge-2" / "h2-response.json",
    },
    "bge-95": {                               # as bge-94, other stored candidates at batches 3 and 4
        "h": RP / "bge-1" / "client" / "cells" / "rp-g-bge-1" / "h-response.json",
        "h2": RP / "bge-1" / "client" / "cells" / "rp-g-bge-1" / "h2-response.json",
        "h3": L / "stage-ae" / "tools-global" / "roots" / "bge-5" / "client" / "cells" / "ae-g-bge-5" / "h-response.json",
        "h4": RP / "bge-2" / "client" / "cells" / "rp-g-bge-2" / "h2-response.json",
    },
}
SCHEDULE = SCHEDULES["xori-90"]
TEMPLATE = {"new": AE5 / "h-model", "resume": AE5 / "h2-model"}
NOTE = b"REHEARSAL (stage-ag/tools/ag_rehearse.py): synthetic provider turn replaying stored candidates; no model " \
       b"was called; not evidence.\n"


def binding_check(art, request_bytes, response_bytes, session):
    sys.path.insert(0, str(ag_g.PEER / "src"))
    try:
        from civ import serv_cti as cti
        return cti.provider_binding(art, request_bytes, response_bytes,
                                    {"model": "claude-opus-5-5", "effort": "high", "session_id": session})
    finally:
        sys.path.remove(str(ag_g.PEER / "src"))


def make_replay(lc):
    def model_turn(self, label, request_local, purpose, targets, iteration, new_session):
        self.require_time(f"model:{label}")
        started = time.monotonic()
        mode = "new" if new_session else "resume"
        src = SCHEDULE.get(label)
        if src is not None:
            resp = src.read_bytes()
        else:
            obj = json.loads((AE5 / "h-response.json").read_text())
            obj["candidates"] = []
            resp = (json.dumps(obj, sort_keys=True) + "\n").encode()
        candidates = json.loads(resp)["candidates"]
        art = self.local / f"{label}-model"
        shutil.copytree(TEMPLATE[mode], art)
        req = Path(request_local).read_bytes()
        (art / "request.json").write_bytes(req)
        (art / "normalized-response.json").write_bytes(resp)
        (art / "prompt.txt").write_bytes(NOTE)
        sys.path.insert(0, str(ag_g.PEER / "src"))
        try:
            from civ.generation import json_bytes
        finally:
            sys.path.remove(str(ag_g.PEER / "src"))
        (art / "last-message.json").write_bytes(json_bytes({"candidates": candidates}))
        flag = "--session-id" if new_session else "--resume"
        for name in ("invocation.json", "launch.json", "completion.json"):
            rec = json.loads((art / name).read_text())
            rec["session_id"] = self.session
            if "session_mode" in rec:
                rec["session_mode"] = mode
            if "session_flag" in rec:
                rec["session_flag"] = flag
            if "command" in rec:
                for f in ("--session-id", "--resume"):
                    if f in rec["command"]:
                        i = rec["command"].index(f)
                        rec["command"][i:i + 2] = [flag, self.session]
            (art / name).write_bytes(json_bytes(rec))
        binding = binding_check(art, req, resp, self.session)
        response = self.local / f"{label}-response.json"
        response.write_bytes(resp)
        end = time.monotonic()
        row = {"label": label, "source": str(src.relative_to(L)) if src else "empty batch (no schedule entry)",
               "candidates": [c.get("id") for c in candidates], "session_mode": mode, "session_id": self.session,
               "binding_ok": bool(binding), "t": self.now()}
        self.record.setdefault("rehearsal", {}).setdefault("turns", []).append(row)
        self.telemetry({"kind": "model", "label": label, "purpose": purpose, "rc": 0, "timeout": 0.0,
                        "wall": end - started, "session_mode": mode, "rehearsal": "replay, no model call"})
        self.after_step(f"model:{label}", end)
        return response, art
    return model_turn


def wrap(AGCell, portable):
    lc = portable.lc
    lc.Cell.model_turn = make_replay(lc)                           # this process only

    class RehearsalCell(AGCell):
        def __init__(self, args, case, cfg, out):
            super().__init__(args, case, cfg, out)
            self.record.setdefault("rehearsal", {}).update(
                label="REHEARSAL: no model call; replayed stored candidates with synthetic provider artifacts; "
                      "short final; not evidence", schedule={k: str(v.relative_to(L)) for k, v in SCHEDULE.items()},
                final_remaining_cap=FINAL_REMAINING)

        def branch_final(self, name, chosen, extra):
            saved = self.deadline
            self.deadline = min(saved, time.monotonic() + FINAL_REMAINING)
            self.record["rehearsal"].setdefault("finals", []).append(
                {"branch": name, "remaining_given": self.deadline - time.monotonic(), "full_remaining": saved -
                 time.monotonic(), "chosen": list(chosen)})
            try:
                return super().branch_final(name, chosen, extra)
            finally:
                self.deadline = saved
    return RehearsalCell


def roster():
    GT.mkdir(parents=True, exist_ok=True)
    cells = {}
    for n in SCHEDULES:
            c, d = n.rsplit("-", 1)
            area = AREA_PREFIX + n
            cells[n] = {"case": c, "cell": f"{TAG}{n}", "config": f"roots/{n}/config.json",
                        "outputs": f"roots/{n}/client", "server_area": area}
            (GT / "roots" / n).mkdir(parents=True, exist_ok=True)
            cfg = GT / "roots" / n / "config.json"
            if not cfg.exists():
                base = json.loads((ag_g.AG_GT / "roots" / "xori-6" / "config.json").read_text())
                cfg.write_text(json.dumps(dict(base, server_area=area), indent=1) + "\n")
    path = GT / "roster.json"
    old = json.loads(path.read_text()) if path.exists() else None
    if old is None or set(old["cells"]) != set(cells):             # add new rehearsal roots; existing entries kept
        if old is not None:
            assert all(old["cells"][k] == cells[k] for k in old["cells"]), "rehearsal roster entry changed"
        path.write_text(json.dumps({"protocol": "boundary-rfram-2026-12-01/stage-ag/PROTOCOL-DRAFT.md (rehearsal)",
                                    "label": "Stage AG rehearsal roots (no model call)", "cells": cells},
                                   indent=1, sort_keys=True) + "\n")


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    global SCHEDULE
    roster()
    root = argv[argv.index("--root") + 1] if "--root" in argv[:-1] else None
    SCHEDULE = SCHEDULES.get(root, SCHEDULE)
    su_g = ag_g.load()
    p = su_g.problems()
    if p:
        print(json.dumps({"refused": p}, indent=1))
        return 2
    sp = ag_g.bind_ag(GT, AREA_PREFIX, CASES, DRAWS, TAG, wrap)
    sp.ROOT_NAMES = tuple(SCHEDULES)                               # the rehearsal roots only (not CASES x DRAWS)
    return sp.main(argv)


if __name__ == "__main__":
    raise SystemExit(main())
