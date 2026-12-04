#!/usr/bin/env python3
"""Role-study final: ONE connected original solve per branch (bh | m2 | shared) on that branch's verified H.

Server tool, staged with shim.py, longh.py and the unchanged fresh-m2/final_m2.py, fresh/final_solve.py,
extended/extend_solve.py and review/fixed_retry.py in $WS/artifacts/serv-role-study-20261129/tools/m2/:

  PYTHONPATH=.:src python3 -B $T/pair_final.py run|audit --ws $WS --case bge --server-cell <cell> --driving pc \
      --branch bh|m2|shared [--remaining <s>] (--expect <id> ... [--long <id> ...|--modular <id> ...] | --expect-none)
  PYTHONPATH=.:src python3 -B $T/pair_final.py plan  ... (zero Jasper, nothing written)

Helper set, gate order (final_m2.FinalM2 for the common direct-proved and the M2 modular H, plus):
  bh: each `--long <id>` whose <cell>/long-<id> proof re-derives `proved_long` (longh.rederive), for an
      eligible, naturally direct-pending H;   m2: `--modular` only;   shared: neither (no pending H/witness).
Witness target: the pin <cell>/role-target.json must equal --driving; this process pins DRIVING_ORDER to it,
and the retained P0 `driving` and (when present) SST target re-derive to exactly it.
Output <cell>/final-<branch>/; script, limit L = min(300, remaining - own elapsed - 30), solve, verification
and immutability are FinalSolve's (fixed_retry.Diagnostic). Exit 0 completed/audit_ok/plan_ok, 2 refused, 3 no_room.
"""

import argparse
from pathlib import Path
import sys

sys.dont_write_bytecode = True
_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(_DIR))
import longh  # noqa: E402  (puts fresh/ and fresh-m2/ on the local test path; imports final_solve)
import final_m2 as f2  # noqa: E402

fsv, fr = f2.fsv, f2.fr
fsv.AREA = longh.AREA                       # this process only: run/audit cells live in the role-study area
BRANCHES = ("bh", "m2", "shared")


class PairFinal(f2.FinalM2):
    def __init__(self, args):
        super().__init__(args)
        self.branch, self.driving, self.long = args.branch, args.driving, list(args.long)
        self.out = self.server_cell / f"final-{self.branch}"
        self.report.update(diagnostic=f"role-study {self.branch} final connected solve", branch=self.branch,
                           driving=self.driving, long_requested=self.long, out=str(self.out))
        for name, mod in (("pair_final.py", sys.modules[__name__]), ("longh.py", longh)):
            self.report["tools"][name] = {"path": str(Path(mod.__file__).resolve()),
                                          "sha256": fr.sha_bytes(Path(mod.__file__).read_bytes())}

    def imports(self):
        super().imports()
        if self.mode == "plan" and not (self.server_cell / longh.PIN).is_file():
            self.report["pin"] = None                  # plan may read an unpinned (e.g. primary) root; --driving pins
        else:
            self.report["pin"] = longh.read_pin(self.server_cell, self.driving)
        fr.native.DRIVING_ORDER = (self.driving,)

    def originals(self):
        expect, self.expect = self.expect, None
        try:
            super().originals()                       # direct + (m2) modular, no cross-check yet
        finally:
            self.expect = expect
        sg = fr.sg
        p0 = sg.p0_state(self.root, self.job)
        if p0["driving"] != self.driving:
            raise fr.Refused("witness", f"P0 driving {p0['driving']} is not the pinned target {self.driving}")
        if (self.root / "sst" / "call.json").is_file():
            target = sg.sst_state(self.root, self.job, p0, depth=sg.depth_of(sg.flow_record(self.root)))["target"]
            if target != self.driving:
                raise fr.Refused("witness", f"SST target {target} is not the pinned target {self.driving}")
            self.report["witness_target"] = target
        have = {p["candidate_id"]: p for p in self.report["original"]["certificates"]}
        for cid in self.long:
            if cid in have:
                raise fr.Refused("original:long", f"{cid} already has a direct or modular certificate")
            got = longh.rederive(self.job, self.workspace, self.root, cid, self.server_cell / f"long-{cid}" / "solve",
                                 self.version, self.api)
            if got["verdict"] != "proved_long":
                raise fr.Refused("original:long", f"{cid} long proof is {got['verdict']}: {got['problems']}")
            have[cid] = {"candidate_id": cid, "kind": "direct_long", "helper_key": None,
                         "expression": got["helper"]["expression"], "long_run_id": got["run_id"],
                         "long_prove_limit_seconds": got["seconds"]}
            self.run_dirs.append(Path(got["run_dir"]))
        chosen = f2.merge((self.report.get("gate") or {}).get("order") or [], have, {}, sg.MAX_HELPERS)
        provenance = [dict(have[c], assume=f"civ_gh_cert_{i}") for i, c in enumerate(chosen, 1)]
        self.helpers = [{"assume": p["assume"], "expression": p["expression"], "helper_key": p["helper_key"],
                         "kind": p["kind"]} for p in provenance]
        if expect is not None and chosen != list(expect):
            raise fr.Refused("original:helpers", f"derived set {chosen} != caller's {list(expect)}")
        self.report["original"].update(certificates=provenance, condition="certified" if chosen else "plain")


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("mode", choices=("run", "audit", "plan"))
    p.add_argument("--ws", required=True)
    p.add_argument("--case", required=True, choices=sorted(fsv.CASES))
    p.add_argument("--server-cell", required=True)
    p.add_argument("--driving", required=True, choices=("rd", "pc"))
    p.add_argument("--branch", required=True, choices=BRANCHES)
    p.add_argument("--remaining", type=float)
    p.add_argument("--reserve", type=float, default=fsv.RESERVE_SECONDS)
    p.add_argument("--modular", action="append", default=[])
    p.add_argument("--long", action="append", default=[])
    g = p.add_mutually_exclusive_group()
    g.add_argument("--expect", action="append", default=[])
    g.add_argument("--expect-none", action="store_true")
    args = p.parse_args(argv)
    if args.mode != "plan" and not (args.expect or args.expect_none):
        p.error("run/audit need --expect ... or --expect-none")
    if (args.branch != "m2" and args.modular) or (args.branch != "bh" and args.long):
        p.error("--modular is only for --branch m2 and --long only for --branch bh")
    if args.mode != "plan" and not set(args.modular + args.long) <= set(args.expect):
        p.error("every --modular/--long id must also be in --expect")
    if args.mode == "run" and args.remaining is None:
        p.error("run needs --remaining")
    if args.reserve < fsv.RESERVE_SECONDS:
        p.error(f"--reserve is at least {fsv.RESERVE_SECONDS} s")
    if args.mode == "plan" and not (args.expect or args.expect_none):
        args.expect = None
    return PairFinal(args).execute()


if __name__ == "__main__":
    raise SystemExit(main())
