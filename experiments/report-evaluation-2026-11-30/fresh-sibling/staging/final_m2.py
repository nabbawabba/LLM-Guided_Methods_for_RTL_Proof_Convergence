#!/usr/bin/env python3
"""Fresh end-to-end M2: the fresh/final_solve.py final connected solve, plus natural modular certificates.

Server tool. Staged unchanged beside fresh/final_solve.py, extended/extend_solve.py and review/fixed_retry.py
(all imported, none copied) in $WS/artifacts/serv-proof-pilot-20261129/tools/fresh-m2/:

  cd $WS/worktrees/flow-integration125 && source $WS/cadencerc >/dev/null 2>&1
  PYTHONPATH=.:src python3 -B $T/final_m2.py run|audit --ws $WS --case <c> --server-cell <cell> [--remaining <s>] \
      (--expect <id> ... [--modular <id> ...] | --expect-none)
  PYTHONPATH=.:src python3 -B $T/final_m2.py plan --ws $WS --case <c> --server-cell <cell> [--modular <id> ...]

Helper set = gate order over (a) the BH derivation of final_solve.FinalSolve (eligible, natural 60 s direct
`proved_global`) and (b) each `--modular <id>`: <cell>/cert-modular-<id>.json of kind modular_q_eq_h, no route,
bound to THIS root and candidate, for a gate-eligible H without a direct proof, re-verified here through
serv_global.verify_certificate (which runs serv_hierarchy_native.verify_modular). Any listed certificate that does
not verify refuses the whole call. Unlisted certificate files are reported, never used. No forced or
trigger-control route is accepted. Everything else (script = p_script(job, H) or the P0 bytes, limit L, one
solve, verification, immutability, exit codes) is FinalSolve's.
"""

import argparse
import json
from pathlib import Path
import sys

sys.dont_write_bytecode = True
_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(_DIR))                                     # server: staged side by side
sys.path.append(str(_DIR.parent / "fresh"))                       # local tests: the fresh BH tool
import final_solve as fsv  # noqa: E402  (imports extend_solve and fixed_retry)

fr = fsv.fr
MODULAR_KIND = "modular_q_eq_h"


def merge(order, direct, modular, max_helpers):
    """Gate order over direct-proved and modular-certified ids; each id once (pure)."""
    return [c for c in order if c in direct or c in modular][:max_helpers]


class FinalM2(fsv.FinalSolve):
    def __init__(self, args):
        super().__init__(args)
        self.modular = list(args.modular)
        self.report["diagnostic"] = "fresh end-to-end M2 final connected solve"
        self.report["modular_requested"] = self.modular
        self.report["tools"]["final_m2.py"] = {"path": str(Path(__file__).resolve()),
                                              "sha256": fr.sha_bytes(Path(__file__).read_bytes())}

    def originals(self):
        expect, self.expect = self.expect, None          # the BH derivation without its own cross-check
        try:
            super().originals()
        finally:
            self.expect = expect
        sg, gate = fr.sg, self.report.get("gate") or {}
        direct = {p["candidate_id"]: p for p in self.report["original"]["certificates"]}
        modular = {}
        for cid in self.modular:
            if not gate or cid not in gate.get("eligible", []) or cid in direct:
                raise fr.Refused("original:modular", f"{cid} is not a gate-eligible H without a direct proof")
            path = self.server_cell / f"cert-modular-{cid}.json"
            cert = json.loads(path.read_bytes())
            binding = cert.get("binding") or {}
            if (cert.get("kind") != MODULAR_KIND or cert.get("route") or binding.get("route")
                    or binding.get("candidate_id") != cid
                    or Path(str(binding.get("global_run_dir", ""))).resolve() != self.root.resolve()):
                raise fr.Refused("original:modular", f"{path.name} is not a natural modular certificate of this run")
            identity = sg.verify_certificate(self.job, self.workspace, cert, self.api)   # verify_modular inside
            modular[cid] = {"candidate_id": cid, "kind": MODULAR_KIND, "helper_key": cert["helper_key"],
                            "expression": identity["expression"], "consumer_phase": cert.get("consumer_phase"),
                            "certificate_sha256": fr.sha_bytes(fr.json_bytes(cert))}
            self.run_dirs.append(Path(cert["consumer_phase"]))
        chosen = merge(gate.get("order") or [], direct, modular, sg.MAX_HELPERS)
        provenance = [dict(direct.get(c) or modular[c], assume=f"civ_gh_cert_{i}") for i, c in enumerate(chosen, 1)]
        self.helpers = [{"assume": p["assume"], "expression": p["expression"], "helper_key": p["helper_key"],
                         "kind": p["kind"]} for p in provenance]
        if expect is not None and chosen != list(expect):
            raise fr.Refused("original:helpers", f"derived set {chosen} != caller's {list(expect)}")
        self.report["original"].update(certificates=provenance, condition="certified" if chosen else "plain")
        self.report["modular"] = {"used": list(modular), "present_files": sorted(
            p.name for p in self.server_cell.glob("cert-modular-*.json"))}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("mode", choices=("run", "audit", "plan"))
    p.add_argument("--ws", required=True)
    p.add_argument("--case", required=True, choices=sorted(fsv.CASES))
    p.add_argument("--server-cell", required=True)
    p.add_argument("--remaining", type=float)
    p.add_argument("--reserve", type=float, default=fsv.RESERVE_SECONDS)
    p.add_argument("--modular", action="append", default=[], help="natural modular certificate id (repeatable)")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--expect", action="append", default=[])
    g.add_argument("--expect-none", action="store_true")
    args = p.parse_args(argv)
    if args.mode != "plan" and not (args.expect or args.expect_none):
        p.error("run/audit need --expect ... or --expect-none")
    if args.expect_none and args.modular:
        p.error("--modular needs the full --expect list")
    if not set(args.modular) <= set(args.expect) and args.mode != "plan":
        p.error("every --modular id must also be in --expect")
    if args.mode == "run" and args.remaining is None:
        p.error("run needs --remaining")
    if args.reserve < fsv.RESERVE_SECONDS:
        p.error(f"--reserve is at least {fsv.RESERVE_SECONDS} s")
    if args.mode == "plan" and not (args.expect or args.expect_none):
        args.expect = None
    return FinalM2(args).execute()


if __name__ == "__main__":
    raise SystemExit(main())
