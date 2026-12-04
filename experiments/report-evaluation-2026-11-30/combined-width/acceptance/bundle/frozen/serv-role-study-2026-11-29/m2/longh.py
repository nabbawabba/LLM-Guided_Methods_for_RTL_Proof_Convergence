#!/usr/bin/env python3
"""BH branch: ONE longer direct proof of a naturally direct-pending global helper (continue direct).

Server tool, staged beside shim.py, pair_final.py and the fresh/extended/review tools:

  PYTHONPATH=.:src python3 -B $T/longh.py run   --ws $WS --case bge --server-cell <cell> --driving pc \
      --candidate <id> --seconds <L>
  PYTHONPATH=.:src python3 -B $T/longh.py audit --ws $WS --case bge --server-cell <cell> --driving pc --candidate <id>

The helper must be gate-eligible in <cell>/root and its ordinary direct proof (root/h-proof-<id>, frozen 60 s,
no route) must re-derive `pending_global`. The script is exactly that retained direct-proof script
(serv_global.proof_script(job, helper, 60)) with ONLY its `set_prove_time_limit 60s` line replaced by L
(extend_solve.swap); same connected design, serv.init, 2P/5E and the one helper assert; 2 engine jobs;
watchdog L + 120. Verification mirrors serv_global.proof_state with the limit L: run bound to this
script/label/jobs/watchdog, clean, serv.init context, connected rosters, 2P + this assert / 5E, one
policy record at L, Jasper version of P0, native status of the helper's own record. Verdicts: proved_long /
refuted_global / pending_long / error. Output <cell>/long-<id>/ (fresh). Exit 0 completed/audit_ok, 2 refused.
"""

import argparse
import json
from pathlib import Path
import sys

sys.dont_write_bytecode = True
_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(_DIR))
_PILOT = _DIR.parent.parent / "serv-proof-pilot-2026-11-29"            # local tests only
sys.path += [str(_PILOT / "fresh"), str(_PILOT / "fresh-m2")]
import final_solve as fsv  # noqa: E402  (imports extend_solve and fixed_retry; patches six cases)

es, fr = fsv.es, fsv.fr
AREA = "artifacts/serv-role-study-20261129"
PIN = "role-target.json"
WATCHDOG_MARGIN, MIN_SECONDS, MAX_SECONDS = 120, 61, 900
VERDICTS = {"proven": "proved_long", "refuted": "refuted_global", "pending": "pending_long"}


def read_pin(server_cell, driving):
    pin = json.loads((Path(server_cell) / PIN).read_bytes())
    if pin.get("target") != driving:
        raise fr.Refused("pin", f"--driving {driving} differs from the cell's pinned target {pin.get('target')}")
    return pin


def natural_pending(sg, job, workspace, root, cid, api):
    """(gate helper, revalidated) for an eligible H whose ordinary direct proof is natively pending_global."""
    record, _ = sg.checked(root, api)
    gate = sg.gate_state(root, job, record, api)
    helper = next((x for x in gate["helpers"] if x["id"] == cid), None)
    if helper is None or not gate["rows"][cid]["eligible"] or gate["problems"]:
        raise fr.Refused("helper", f"{cid} is not a gate-eligible helper of this root")
    rev = sg.revalidate_helper(job, workspace, str(root), cid, api)
    d = rev["direct"] or {}
    if d.get("verdict") != "pending_global" or d.get("route") or (d.get("policy") or {}).get("prove_seconds") != 60:
        raise fr.Refused("helper", f"{cid} direct proof is not a natural 60 s pending_global ({d.get('verdict')})")
    return helper, rev


def long_script(sg, job, helper, root, seconds):
    base = sg.proof_script(job, helper, fr.ORIGINAL_SECONDS)
    if (Path(root) / f"h-proof-{helper['id']}" / "script.tcl").read_bytes() != base:
        raise fr.Refused("script", "the retained direct-proof script differs from proof_script re-derived now")
    script, diff = es.swap(base, seconds, fr.native.policy_line)
    return base, script, diff


def check(result, manifest, stage_dir, script, run_label, watchdog, helper, version, seconds):
    """proof_state's checks for a long limit; returns (verdict, problems, rows)."""
    sg, cti, h, native = fr.sg, fr.cti, fr.h, fr.native
    problems = []
    if (manifest.get("run_id") != result.get("run_id") or manifest.get("label") != run_label
            or Path(str(manifest.get("script", ""))).resolve() != (Path(stage_dir) / "script.tcl").resolve()
            or manifest.get("script_sha256") != fr.digest(script) or manifest.get("engine_jobs") != 2
            or float(manifest.get("watchdog_seconds", -1)) != float(watchdog)):
        problems.append("run manifest is not bound to this script, label, jobs 2 and watchdog")
    events = result.get("events") or []
    for name, fn in (("serv_context", lambda: fr.serv_helper.check_native(result, native.descriptor(), "global")),
                     ("rosters", lambda: h.check_rosters(events, "connected"))):
        try:
            fn()
        except (OSError, ValueError, KeyError) as exc:
            problems.append(f"{name}: {exc}")
    if not native.policy_ok(result, "consumer", seconds):
        problems.append(f"native proof policy is not one consumer record at {seconds} s, engine auto")
    try:
        if native.jasper_version(result) != version:
            problems.append("Jasper version differs from P0")
    except (OSError, ValueError, KeyError) as exc:
        problems.append(f"jasper version: {exc}")
    problems += cti.roster_problems(events, list(h.TARGETS.values()) + [cti.embedded(helper["assert"])],
                                    list(h.ASSUMPTIONS))
    rows = cti.property_rows(events, sg.PROOF_KIND, (helper["assert"], cti.embedded(helper["assert"])))
    status, _ = cti.native_status(rows)
    return ("error" if problems else VERDICTS.get(status, "error")), problems, rows


def rederive(job, workspace, root, cid, stage_dir, version, api):
    """Re-derive a retained long proof (used by audit and by pair_final): (verdict, helper, run_dir, seconds)."""
    sg, cti = fr.sg, fr.cti
    helper, _ = natural_pending(sg, job, workspace, root, cid, api)
    limits = sg.PROVE_LIMIT.findall((Path(stage_dir) / "script.tcl").read_text())
    if len(limits) != 1 or not MIN_SECONDS <= int(limits[0]) <= MAX_SECONDS:
        raise fr.Refused("long", f"retained long limit {limits} outside {MIN_SECONDS}..{MAX_SECONDS}")
    seconds = int(limits[0])
    _, script, _ = long_script(sg, job, helper, root, seconds)
    if (Path(stage_dir) / "script.tcl").read_bytes() != script:
        raise fr.Refused("long", "retained long script differs from the re-derived one")
    result, manifest = cti.reread(stage_dir)
    verdict, problems, rows = check(result, manifest, stage_dir, script, sg.label(job, f"long_h_proof_{helper['query']}"),
                                    seconds + WATCHDOG_MARGIN, helper, version, seconds)
    return {"verdict": verdict, "problems": problems, "helper": helper, "run_id": result["run_id"],
            "run_dir": result["run_dir"], "seconds": seconds,
            "native_time": (rows[0] if rows else {}).get("time")}


class LongProof(fr.Diagnostic):
    def __init__(self, args):
        super().__init__(argparse.Namespace(ws=args.ws, case=args.case, condition="certified",
                                            plan=args.mode != "run", watchdog=None))
        self.mode, self.cid, self.driving, self.seconds = args.mode, args.candidate, args.driving, args.seconds
        self.server_cell = Path(args.server_cell).resolve()
        if not self.server_cell.is_relative_to(self.ws / AREA):
            raise SystemExit(f"--server-cell must be under {self.ws / AREA}")
        self.cell, self.out = self.server_cell / "root", self.server_cell / f"long-{args.candidate}"
        self.report.update({"diagnostic": "role-study BH branch: longer direct H proof", "mode": args.mode,
                            "candidate": self.cid, "driving": self.driving, "out": str(self.out),
                            "server_cell": str(self.server_cell), "prove_limit_seconds": args.seconds})

    def imports(self):
        super().imports()
        read_pin(self.server_cell, self.driving)
        fr.native.DRIVING_ORDER = (self.driving,)        # the cell's pinned SST target (shim.py), this process

    def prepare(self):
        sg = fr.sg
        self.root, self.api = self.cell, sg.request_api()
        record, self.job = sg.checked(self.root, self.api)
        if "parent" in record or fr.native.job_record(self.job)["case_id"] != fsv.CASES[self.a.case]:
            raise fr.Refused("original", "not the root run of this case")
        self.workspace = record["workspace"]
        _, self.version, p0_run = self.original_stage("p0", ())
        self.helper, rev = natural_pending(sg, self.job, self.workspace, self.root, self.cid, self.api)
        self.run_dirs = [Path(p0_run["run_dir"]), self.ws / "artifacts" / "runs" / str(rev["direct"].get("run_id"))]

    def execute(self):
        before, made_out = None, False
        try:
            if self.mode == "run":
                if not (isinstance(self.seconds, int) and MIN_SECONDS <= self.seconds <= MAX_SECONDS):
                    raise fr.Refused("limit", f"--seconds must be {MIN_SECONDS}..{MAX_SECONDS}")
                if self.out.exists():
                    raise fr.Refused("output", "a long proof already exists for this helper; it runs at most once")
                self.out.mkdir()
                made_out = True
            elif not (self.out / "solve" / "call.json").is_file():
                raise fr.Refused("audit", "no retained long proof")
            self.imports()
            before = {"cell": fr.tree_digest(self.cell), "runs": []}
            self.prepare()
            before["runs"] = [fr.tree_digest(d, True) for d in self.run_dirs]
            if self.mode == "run":
                fr.SECONDS = self.seconds
                self.a.watchdog = float(self.seconds + WATCHDOG_MARGIN)
                base, self.script, diff = long_script(fr.sg, self.job, self.helper, self.root, self.seconds)
                self.label = fr.sg.label(self.job, f"long_h_proof_{self.helper['query']}")
                self.report["script"] = {"base_sha256": fr.digest(base), "sha256": fr.digest(self.script), "diff": diff}
                self.report.update(watchdog_seconds=self.a.watchdog)
                self.launch()
                stage = self.out / "solve"
            else:
                stage = self.out / "solve"
            got = rederive(self.job, self.workspace, self.root, self.cid, stage, self.version, self.api)
            self.report.update(verdict=got["verdict"], problems=got["problems"], run_id=got["run_id"],
                               prove_limit_seconds=got["seconds"], native_time=got["native_time"],
                               status="completed" if self.mode == "run" else "audit_ok")
        except fr.Refused as exc:
            self.report["status"], self.report["refusal"] = "refused", {"where": exc.where, "reason": exc.reason}
        except Exception as exc:
            self.report["status"] = "refused"
            self.report["refusal"] = {"where": "exception", "reason": f"{type(exc).__name__}: {exc}"}
        finally:
            self.close(before)
            data = (json.dumps(self.report, indent=2, sort_keys=True, default=str) + "\n").encode()
            if made_out:
                with (self.out / "result.json").open("xb") as f:
                    f.write(data)
            sys.stdout.write(data.decode())
        return 0 if self.report["status"] in ("completed", "audit_ok") else 2


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("mode", choices=("run", "audit"))
    p.add_argument("--ws", required=True)
    p.add_argument("--case", required=True, choices=sorted(fsv.CASES))
    p.add_argument("--server-cell", required=True)
    p.add_argument("--driving", required=True, choices=("rd", "pc"))
    p.add_argument("--candidate", required=True)
    p.add_argument("--seconds", type=int)
    args = p.parse_args(argv)
    if args.mode == "run" and args.seconds is None:
        p.error("run needs --seconds")
    return LongProof(args).execute()


if __name__ == "__main__":
    raise SystemExit(main())
