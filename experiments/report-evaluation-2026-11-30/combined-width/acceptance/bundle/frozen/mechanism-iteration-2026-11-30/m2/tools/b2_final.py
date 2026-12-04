#!/usr/bin/env python3
"""B2 final: ONE connected original 2P solve per branch on root H + (optional) child-batch H.

Thin subclass of the unchanged role-study pair_final.PairFinal (root: direct certified + --long/--modular, pin,
witness-target checks, out <cell>/final-<branch>/, FinalSolve script/limit/verification/immutability). Adds the
child global run <cell>/child (frozen `serv_global init --parent`), appended after the root set in gate order:
  direct   eligible child H whose natural 60 s direct proof is proved_global (fresh/final_solve.select), each
           re-certified through serv_global.verify_certificate;
  --child-long <id>     <cell>/long-child-<id> re-derives proved_long (longh.rederive on the child run);
  --child-modular <id>  <cell>/cert-modular-<id>.json: natural modular_q_eq_h bound to the CHILD run, verified
                        through serv_global.verify_certificate (verify_modular inside).
The child must be this root's child on the pinned target. --expect-child is cross-checked exactly.

  PYTHONPATH=.:src python3 -B $T/b2_final.py run|audit|plan --ws $WS --case bge --server-cell <cell> --driving pc \
      --branch bh|m2|shared [--remaining <s>] (--expect <id> ... | --expect-none) [--long|--modular <id> ...] \
      [--expect-child <id> ... [--child-long <id> ...|--child-modular <id> ...]]
"""

import argparse
import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True
_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(_DIR))
import longc  # noqa: E402  (sets the mechanism-iteration area before pair_final reads it)
import pair_final as pf  # noqa: E402

longh, fr, fsv = longc.longh, pf.fr, pf.fsv
fsv.AREA = longc.AREA


class B2Final(pf.PairFinal):
    def __init__(self, args):
        super().__init__(args)
        self.expect_child, self.child_long, self.child_modular = args.expect_child, args.child_long, args.child_modular
        self.child = self.server_cell / "child"
        self.report.update(diagnostic=f"mechanism-iteration B2 {self.branch} final", expect_child=self.expect_child,
                           child_long=self.child_long, child_modular=self.child_modular)
        for name, mod in (("b2_final.py", sys.modules[__name__]), ("longc.py", longc)):
            self.report["tools"][name] = {"path": str(Path(mod.__file__).resolve()),
                                          "sha256": fr.sha_bytes(Path(mod.__file__).read_bytes())}

    def originals(self):
        super().originals()                                      # root set, cross-checked against --expect
        if self.expect_child is None and not (self.child_long or self.child_modular):
            return
        sg = fr.sg
        if not self.helpers:
            raise fr.Refused("child", "a child batch needs a certified root set")
        record, job = sg.checked(self.child, self.api)
        if ("parent" not in record or Path(record["parent"]["global_run_dir"]).resolve() != self.root.resolve()
                or Path(job).resolve() != Path(self.job).resolve() or record["parent"].get("target") != self.driving):
            raise fr.Refused("child", "the child is not this root's child batch on the pinned target")
        gate = sg.gate_state(self.child, self.job, record, self.api)
        if gate["problems"]:
            raise fr.Refused("child", f"child gate does not re-derive cleanly: {gate['problems']}")
        order = [x["id"] for x in gate["helpers"]]
        eligible = [c for c in order if gate["rows"][c]["eligible"]]
        rev = {c: sg.revalidate_helper(self.job, self.workspace, str(self.child), c, self.api) for c in eligible}
        have = {}
        for cid in fsv.select(gate["rows"], order, {c: r["direct"] for c, r in rev.items()}, sg.MAX_HELPERS):
            cert = sg.certificate("direct_global", str(self.child), cid, rev[cid]["helper_key"])
            identity = sg.verify_certificate(self.job, self.workspace, cert, self.api)
            have[cid] = {"kind": "direct_global", "helper_key": rev[cid]["helper_key"],
                         "expression": identity["expression"], "certificate_sha256": fr.sha_bytes(fr.json_bytes(cert)),
                         "direct_run_id": rev[cid]["direct"].get("run_id")}
            self.run_dirs.append(self.ws / "artifacts" / "runs" / str(rev[cid]["direct"].get("run_id")))
        for cid in self.child_long:
            if cid in have or cid not in eligible:
                raise fr.Refused("child:long", f"{cid} is not an eligible child H without a direct proof")
            got = longh.rederive(self.job, self.workspace, self.child, cid,
                                 longc.out_dir(self.server_cell, "child", cid) / "solve", self.version, self.api)
            if got["verdict"] != "proved_long":
                raise fr.Refused("child:long", f"{cid} long proof is {got['verdict']}: {got['problems']}")
            have[cid] = {"kind": "direct_long", "helper_key": rev[cid]["helper_key"],
                         "expression": got["helper"]["expression"], "long_run_id": got["run_id"]}
            self.run_dirs.append(Path(got["run_dir"]))
        for cid in self.child_modular:
            if cid in have or cid not in eligible:
                raise fr.Refused("child:modular", f"{cid} is not an eligible child H without a direct proof")
            cert = json.loads((self.server_cell / f"cert-modular-{cid}.json").read_bytes())
            b = cert.get("binding") or {}
            if (cert.get("kind") != "modular_q_eq_h" or cert.get("route") or b.get("route")
                    or b.get("candidate_id") != cid or Path(str(b.get("global_run_dir", ""))).resolve()
                    != self.child.resolve()):
                raise fr.Refused("child:modular", f"cert-modular-{cid}.json is not a natural certificate of the child")
            identity = sg.verify_certificate(self.job, self.workspace, cert, self.api)
            have[cid] = {"kind": "modular_q_eq_h", "helper_key": cert["helper_key"], "expression": identity["expression"],
                         "consumer_phase": cert.get("consumer_phase"),
                         "certificate_sha256": fr.sha_bytes(fr.json_bytes(cert))}
            self.run_dirs.append(Path(cert["consumer_phase"]))
        chosen = [c for c in order if c in have][:sg.MAX_HELPERS]
        if self.expect_child is not None and chosen != list(self.expect_child):
            raise fr.Refused("child", f"derived child set {chosen} != caller's {list(self.expect_child)}")
        base = len(self.helpers)
        prov = self.report["original"]["certificates"]
        for i, cid in enumerate(chosen, base + 1):
            h = dict(have[cid], candidate_id=cid, batch="child", assume=f"civ_gh_cert_{i}")
            prov.append(h)
            self.helpers.append({"assume": h["assume"], "expression": h["expression"], "helper_key": h["helper_key"],
                                 "kind": h["kind"]})
        if len({x["helper_key"] for x in self.helpers}) != len(self.helpers):
            raise fr.Refused("child", "a helper identity appears twice in the root-plus-child set")
        for stage in ["sst", "gate"] + [f"h-proof-{c}" for c in eligible if (self.child / f"h-proof-{c}").is_dir()]:
            self.run_dirs.append(self.child / stage)
        self.report["original"]["condition"] = "root+child" if chosen else self.report["original"]["condition"]
        self.report["child"] = {"gate_run_id": gate["run_id"], "order": order, "eligible": eligible, "chosen": chosen,
                                "direct": {c: (r["direct"] or {}).get("verdict") for c, r in rev.items()},
                                "sst_target": gate.get("sst", {}).get("target") if isinstance(gate.get("sst"), dict) else None}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("mode", choices=("run", "audit", "plan"))
    p.add_argument("--ws", required=True)
    p.add_argument("--case", required=True, choices=sorted(fsv.CASES))
    p.add_argument("--server-cell", required=True)
    p.add_argument("--driving", required=True, choices=("rd", "pc"))
    p.add_argument("--branch", required=True, choices=pf.BRANCHES)
    p.add_argument("--remaining", type=float)
    p.add_argument("--reserve", type=float, default=fsv.RESERVE_SECONDS)
    p.add_argument("--modular", action="append", default=[])
    p.add_argument("--long", action="append", default=[])
    p.add_argument("--expect-child", action="append")
    p.add_argument("--child-long", action="append", default=[])
    p.add_argument("--child-modular", action="append", default=[])
    g = p.add_mutually_exclusive_group()
    g.add_argument("--expect", action="append", default=[])
    g.add_argument("--expect-none", action="store_true")
    args = p.parse_args(argv)
    if args.mode != "plan" and not (args.expect or args.expect_none):
        p.error("run/audit need --expect ... or --expect-none")
    if (args.branch != "m2" and (args.modular or args.child_modular)) or \
            (args.branch != "bh" and (args.long or args.child_long)):
        p.error("modular certificates only on --branch m2, long proofs only on --branch bh")
    if args.mode != "plan" and not set(args.modular + args.long) <= set(args.expect):
        p.error("every --modular/--long id must also be in --expect")
    if not set(args.child_modular + args.child_long) <= set(args.expect_child or []):
        p.error("every --child-modular/--child-long id must also be in --expect-child")
    if args.expect_child is not None and args.expect_none:
        p.error("a child batch needs a certified root set (--expect ...)")
    if args.mode == "run" and args.remaining is None:
        p.error("run needs --remaining")
    if args.mode == "plan" and not (args.expect or args.expect_none):
        args.expect = None
    return B2Final(args).execute()


if __name__ == "__main__":
    raise SystemExit(main())
