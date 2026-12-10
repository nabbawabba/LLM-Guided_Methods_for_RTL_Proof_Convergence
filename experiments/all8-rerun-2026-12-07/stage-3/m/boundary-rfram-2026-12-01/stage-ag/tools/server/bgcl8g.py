#!/usr/bin/env python3
"""Stage AG branch final: the Stage U entry (ucase.apply, then the Stage P bgcl8.py bytes as __main__) with ONE
addition for the opt-in global batch cap. Each `--ag-batch <run>:<id>` names a certified helper of a later capped
batch run <cell>/<run> (run = batch2 .. batch6, created by `serv_global init --parent P --h-batch-cap N --batch n`).
The arguments are removed from argv before bgcl8.py (and its detstamp sidecar) reads it, so a call without them is
the Stage U call exactly. With them, b2_final.B2Final.originals (the class bgfc's CFinal calls as BASE) first runs the
stock root + child derivation, unchanged, then appends each level in the given order:

  * the run passes serv_global.checked (its whole parent chain re-derived from the native runs, bounded by its cap);
  * its parent is the root, the stock child (only when the child contributed helpers) or an earlier listed level, its
    binding's target is the pinned driving target, and the helper keys its parent binding assumed are EXACTLY the
    keys accumulated so far (so every level assumed every helper certified before it, and nothing else);
  * its gate re-derives cleanly; the helpers chosen are the eligible ones whose natural 60 s direct proof is
    proved_global (final_solve.select, as the child block), each re-certified through serv_global.verify_certificate;
    the derived list must equal the caller's ids for that run exactly;
  * they are appended as civ_gh_cert_<i> after the root and child sets, with provenance batch=<run>; one helper
    identity never appears twice; the level's SST, gate and direct proof run directories join the immutability set.

  PYTHONPATH=.:src python3 -B $T/bgcl8g.py run|audit --ws $WS --case add --server-cell <cell> --driving rd \
      --branch shared --remaining <s> (--expect <id> ... | --expect-none) [--expect-child <id> ...] \
      [--ag-batch batch3:<id> ...]
"""
import re
import runpy
import sys
from pathlib import Path

sys.dont_write_bytecode = True
_DIR = Path(__file__).resolve().parent
if str(_DIR) not in sys.path:
    sys.path.insert(0, str(_DIR))
RUN = re.compile(r"batch[2-6]")
CID = re.compile(r"h_[A-Za-z0-9_]+")
LEVELS = []                                  # [(run, [ids])] in the caller's order


def split_argv(argv):
    """(argv without --ag-batch pairs, [(run, [ids])]); a run's ids must be contiguous and runs distinct."""
    rest, levels, i = [], [], 0
    while i < len(argv):
        if argv[i] != "--ag-batch":
            rest.append(argv[i])
            i += 1
            continue
        if i + 1 >= len(argv):
            raise SystemExit("--ag-batch needs <run>:<candidate id>")
        run, _, cid = argv[i + 1].partition(":")
        if not RUN.fullmatch(run) or not CID.fullmatch(cid):
            raise SystemExit(f"--ag-batch {argv[i + 1]!r}: expected batch<2..6>:h_<id>")
        if levels and levels[-1][0] == run:
            levels[-1][1].append(cid)
        elif any(r == run for r, _ in levels):
            raise SystemExit(f"--ag-batch: the ids of {run} must be contiguous")
        else:
            levels.append((run, [cid]))
        i += 2
    return rest, levels


def extend(self, levels):
    """Append the later batch levels to self.helpers / report (after the stock root + child derivation)."""
    import b2_final
    fr, fsv = b2_final.fr, b2_final.fsv
    sg = fr.sg
    child_ids = (self.report.get("child") or {}).get("chosen") or []
    allowed = {self.root.resolve()} | ({self.child.resolve()} if child_ids else set())
    prov, rows = self.report["original"]["certificates"], []
    for run, expected in levels:
        d = self.server_cell / run
        record, job = sg.checked(d, self.api)
        p = record.get("parent") or {}
        parent = Path(str(p.get("global_run_dir", ""))).resolve()
        if "h_batch_cap" not in record or parent not in allowed or Path(job).resolve() != Path(self.job).resolve() \
                or p.get("target") != self.driving:
            raise fr.Refused(f"ag:{run}", "not a capped batch of this cell's chain on the pinned target")
        assumed = [c.get("helper_key") for c in p.get("certificates") or []]
        if assumed != [x["helper_key"] for x in self.helpers]:
            raise fr.Refused(f"ag:{run}", f"the batch assumed {assumed}, not exactly the helpers accumulated before it")
        gate = sg.gate_state(d, self.job, record, self.api)
        if gate["problems"]:
            raise fr.Refused(f"ag:{run}", f"gate does not re-derive cleanly: {gate['problems']}")
        order = [x["id"] for x in gate["helpers"]]
        eligible = [c for c in order if gate["rows"][c]["eligible"]]
        rev = {c: sg.revalidate_helper(self.job, self.workspace, str(d), c, self.api) for c in eligible}
        have = {}
        for cid in fsv.select(gate["rows"], order, {c: r["direct"] for c, r in rev.items()}, sg.MAX_HELPERS):
            cert = sg.certificate("direct_global", str(d), cid, rev[cid]["helper_key"])
            identity = sg.verify_certificate(self.job, self.workspace, cert, self.api)
            have[cid] = {"kind": "direct_global", "helper_key": rev[cid]["helper_key"],
                         "expression": identity["expression"], "certificate_sha256": fr.sha_bytes(fr.json_bytes(cert)),
                         "direct_run_id": rev[cid]["direct"].get("run_id")}
            self.run_dirs.append(self.ws / "artifacts" / "runs" / str(rev[cid]["direct"].get("run_id")))
        chosen = [c for c in order if c in have][:sg.MAX_HELPERS]
        if chosen != list(expected):
            raise fr.Refused(f"ag:{run}", f"derived set {chosen} != caller's {list(expected)}")
        base = len(self.helpers)
        for i, cid in enumerate(chosen, base + 1):
            h = dict(have[cid], candidate_id=cid, batch=run, assume=f"civ_gh_cert_{i}")
            prov.append(h)
            self.helpers.append({"assume": h["assume"], "expression": h["expression"], "helper_key": h["helper_key"],
                                 "kind": h["kind"]})
        if len({x["helper_key"] for x in self.helpers}) != len(self.helpers):
            raise fr.Refused(f"ag:{run}", "a helper identity appears twice in the accumulated set")
        for stage in ["sst", "gate"] + [f"h-proof-{c}" for c in eligible if (d / f"h-proof-{c}").is_dir()]:
            self.run_dirs.append(d / stage)
        allowed.add(d.resolve())
        rows.append({"run": run, "batch": record.get("batch"), "cap": record.get("h_batch_cap"),
                     "basis": p.get("basis", "retry"), "parent": parent.name, "gate_run_id": gate["run_id"],
                     "order": order, "eligible": eligible, "chosen": chosen,
                     "direct": {c: (r["direct"] or {}).get("verdict") for c, r in rev.items()}})
    self.report["ag_levels"] = rows
    self.report["original"]["condition"] = "accumulated batches"


def install(levels):
    import b2_final
    B = b2_final.B2Final
    if getattr(B, "_ag_installed", False):
        raise SystemExit("bgcl8g: installed twice")
    stock = B.originals

    def originals(self):
        stock(self)
        if levels:
            extend(self, levels)
    B.originals, B._ag_installed = originals, True


if __name__ == "__main__":
    import ucase
    rest, LEVELS[:] = split_argv(sys.argv[1:])
    ucase.apply()                                # lcpc chain first (area and pin), as bgcl8u.py
    import a8w                                   # all-8 (stage-3): as stage-1's bgcl8a8u.py, longh.check bound to
    import lcpc                                  # fixed_retry.FINAL_JOBS so a long continuation proved at 8 re-derives
    a8w.patch_longh(lcpc.longc.longh)
    import a8o                                   # all-8 (stage-3): stage-1's a8o.bind, as its bgcl8a8v.py: the root
    a8o.bind(lcpc.longc.fr)                      # P0 / retry re-read inside the final at the root's declared width
    install(LEVELS)
    path = _DIR / "bgcl8.py"
    sys.argv[:] = [str(path)] + rest
    runpy.run_path(str(path), run_name="__main__")
