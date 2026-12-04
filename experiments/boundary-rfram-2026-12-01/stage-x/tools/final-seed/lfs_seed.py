#!/usr/bin/env python3
"""Stage X seeded final: lfs_i.py (Stage I final, staged unchanged beside this file, with lfs_w8.py) for cells whose
loop carries opt-in seed contracts (`serv_bc_loop init --seed-contracts`, commit on feat/rfram-if-divergence-20261202).

lfs_w8.collect reads only the rounds' gate-bound provider phases, so it would silently omit the seed contracts a
seeded consumer assumed. This file replaces lfs_w8.collect, process-locally, by `collect` below: a verbatim copy of
lfs_w8.collect (sha256 pinned in LFS_W8_SHA) whose only additions are (1) before the rounds, every seed provider
phase of loop.json `seed.providers` is re-derived by native.load_certified(require_gate=True, seed_phases=[phase])
and its proved seeds are included as round-0 contracts (a phase with nothing proved is recorded as excluded), and (2)
the mapping keeps the seed origin keys. For a loop without `seed`, the original lfs_w8.collect runs unchanged.
Contract scope, transfer, H mapping, the cut / connected finals and every other step are lfs_i's and lfs_w8's.

  PYTHONPATH=.:src python3 -B lfs_seed.py plan|run WS CELL ...   (exactly lfs_i.py's arguments)
"""
import hashlib
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(HERE))
import lfs_i  # noqa: E402
import lfs_w8 as base  # noqa: E402

LFS_I_SHA = "752460b140d5edf0efe391402ed8b872afccee71cc12a6b6fc432edd737ab0f8"
LFS_W8_SHA = "a316fcae1154173d1ebcfa86e43716eb382deb18fdfc025f8befbb8c9f1bfe25"
ORIGINAL_COLLECT = base.collect
Refused, contract_scope, identifiers, port_map = base.Refused, base.contract_scope, base.identifiers, base.port_map
json = base.json


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def seeded_collect(d, cell, ws):
    """lfs_w8.collect with the loop's seed contracts (round 0) included first; see the module docstring."""
    native, h, sg = d.native, d.h, d.sg
    loop = json.loads((cell / "loop" / "loop.json").read_bytes())
    job = Path(loop["job"])
    if loop.get("loop") != "serv_bc_loop" or job.resolve() != (cell / "job").resolve():
        raise Refused("cell", f"{cell}/loop is not the serv_bc_loop of {cell}/job")
    if loop.get("goal_binding"):
        raise Refused("cell", "a Q=H loop is not a BC/M1 cell")
    boundary = native.boundary_of(job)
    rounds = loop.get("rounds") or []
    consumers = [r["consumer"] for r in rounds if r.get("consumer")]
    if not consumers:
        raise Refused("cell", "no consumer was run")
    excluded, contracts, providers = [], [], []

    # --- seed contracts (the only addition): each seed provider phase re-derived through the native seed binding ---
    seed = loop.get("seed") or {}
    for i, phase in enumerate(seed.get("providers") or [], 1):
        try:
            certified = native.load_certified(job, [phase], boundary, ws, require_gate=True, seed_phases=[phase])
        except (native.Refused, OSError, ValueError, KeyError) as exc:
            excluded.append({"kind": "seed_provider", "round": 0, "batch": i, "phase": phase, "reason": str(exc)})
            continue
        for c in certified:
            if c.get("origin") != "seed" or any(x["assume"] == c["assume"] for x in contracts):
                raise Refused("contracts", f"{c['assume']} is not a distinct seed contract")
            contracts.append(dict(c, round=0))
        providers.append(phase)

    for k, entry in enumerate(rounds, 1):
        phase = entry.get("provider")
        if not phase:
            continue
        try:
            certified = native.load_certified(job, [phase], boundary, ws, require_gate=True)
        except (native.Refused, OSError, ValueError, KeyError) as exc:
            excluded.append({"kind": "contract_provider", "round": k, "phase": phase, "reason": str(exc)})
            continue
        gate = str(Path(entry.get("blocking") or "").resolve())
        for c in certified:
            if c.get("gate_phase") != gate:
                excluded.append({"kind": "contract", "round": k, "name": c["name"],
                                 "reason": f"bound to gate {c.get('gate_phase')}, not its round's {gate}"})
            elif any(x["assume"] == c["assume"] for x in contracts):
                same = next(x for x in contracts if x["assume"] == c["assume"])
                if same["consumer_expression"] != c["consumer_expression"]:
                    raise Refused("contracts", f"{c['assume']} certified twice with different text")
                excluded.append({"kind": "contract", "round": k, "name": c["name"], "reason": "duplicate of round "
                                 f"{same['round']} (identical text), assumed once"})
            else:
                contracts.append(dict(c, round=k))
        providers.append(phase)
        try:   # report the provider's other candidates (refuted / pending / unsupported), never assumed
            record = json.loads((Path(phase) / "record.json").read_bytes())
            ev = native.provider_evidence(job, phase, ws, record.get("call"))
            for row in ev["contracts"]:
                if row.get("verdict") != "proved":
                    excluded.append({"kind": "contract", "round": k, "name": row.get("name"),
                                     "reason": f"provider verdict {row.get('verdict') or 'unsupported'}"})
        except (native.Refused, OSError, ValueError, KeyError) as exc:
            excluded.append({"kind": "contract_report", "round": k, "phase": phase, "reason": str(exc)})

    last = consumers[-1]
    evidence = native.revalidate_consumer(job, last, ws)
    if not evidence.get("cut_valid"):
        raise Refused("consumer", f"{last} cut does not re-derive valid: {evidence.get('problems')}")
    record = json.loads((Path(last) / "record.json").read_bytes())
    events, errors = d.runner.read_events(Path(record["call"]["run_dir"]) / "events.jsonl")
    if errors or record["call"]["run_id"] != evidence["run_id"]:
        raise Refused("consumer", f"{last} events do not re-read")
    ports = port_map(events, boundary)
    for c in list(contracts):
        problems = contract_scope(c["consumer_expression"], boundary, ports)
        if c["consumer_expression"] != h.bind(c["expression"], boundary, "consumer", c.get("shape")):
            problems.append("connected text is not the frozen binding of the provider text")
        if problems:
            contracts.remove(c)
            excluded.append({"kind": "contract", "round": c["round"], "name": c["name"], "reason": problems})
    transfer = native.transfer_check(evidence["checks"], contracts, boundary) if contracts else None
    if transfer is not None and not transfer["closed"]:
        excluded += [{"kind": "contract", "round": c["round"], "name": c["name"],
                      "reason": f"structural transfer not closed: {transfer['missing']}"} for c in contracts]
        contracts = []

    helpers = []
    for k, entry in enumerate(rounds, 1):
        batch = entry.get("helper") or {}
        if not batch:
            continue
        if batch.get("gate"):
            try:
                gate = native.revalidate_helper_gate(job, ws, batch["gate"])
                for cid, row in sorted(gate["candidates"].items()):
                    if not row.get("eligible"):
                        excluded.append({"kind": "local_helper", "round": k, "candidate_id": cid,
                                         "reason": f"not gate eligible ({row.get('feedback')})"})
            except (native.Refused, OSError, ValueError, KeyError) as exc:
                excluded.append({"kind": "local_helper_gate", "round": k, "phase": batch["gate"], "reason": str(exc)})
        proofs = batch.get("proofs") or {}
        order = [c for c in (batch.get("gate_summary") or {}).get("eligible", []) if c in proofs]
        order += sorted(set(proofs) - set(order))          # never lose one; order only names assumptions
        for cid in order:
            try:
                [lifted] = native.load_local(job, ws, [proofs[cid]], contracts)
            except (native.Refused, OSError, ValueError, KeyError) as exc:
                excluded.append({"kind": "local_helper", "round": k, "candidate_id": cid, "phase": proofs[cid],
                                 "reason": str(exc)})
                continue
            if any(x["assume"] == lifted["assume"] for x in helpers):
                raise Refused("helpers", f"duplicate local helper {lifted['assume']}")
            cut_names = sorted({t for t in identifiers(lifted["expression"])
                                if t == boundary.instance or t.startswith(boundary.instance + ".")})
            helpers.append(dict(lifted, round=k, names_in_cut_instance=cut_names))

    assumptions = ([{"assume": c["assume"], "expression": c["consumer_expression"]} for c in contracts]
                   + [{"assume": x["assume"], "expression": x["expression"]} for x in helpers])
    if len({a["assume"] for a in assumptions}) != len(assumptions):
        raise Refused("assumptions", "duplicate assumption name")
    version = native.jasper_version({"run_dir": record["call"]["run_dir"]})
    return {
        "job": str(job), "case_id": native.job_record(job)["case_id"], "boundary": boundary.key,
        "instance": boundary.instance, "guard": sg.guard_pin(job), "jasper_version": version,
        "last_consumer": {"phase": last, "run_id": evidence["run_id"],
                          "targets": {t: v.get("verdict") for t, v in evidence["targets"].items()},
                          "imports": [c.get("provider_phase") for c in record.get("contracts") or []]},
        "port_map": ports, "transfer": transfer,
        "contracts": [{k: c.get(k) for k in ("round", "name", "assume", "shape", "expression",
                                             "consumer_expression", "provider_phase", "provider_run_id",
                                             "gate_phase", "gate_run_id", "local_parameters", "origin",
                                             "seed_source_cell", "seed_source_id", "seed_source_round",
                                             "seed_text_sha256", "seed_sha256")} for c in contracts],
        "local_helpers": [{k: x.get(k) for k in ("round", "candidate_id", "assume", "expression", "proof_phase",
                                                 "proof_run_id", "consumer_phase", "contracts_used",
                                                 "names_in_cut_instance")} for x in helpers],
        "excluded": excluded, "assumptions": assumptions,
        "basis": {"contracts": "frozen load_certified (gate-bound provider re-derivation; seed contracts, round 0: "
                               "seed-bound provider re-derivation in this job's own provider scope) + transfer_check "
                               "over the last consumer's connected module/parameter/clock readbacks",
                  "local_helpers": "frozen load_local re-derivation (proved_local in a valid-cut consumer) with "
                                   "every contract it used included here; connected traces are consumer traces"},
    }


def collect(d, cell, ws):
    """The seeded copy for a loop with `seed`, else lfs_w8.collect unchanged."""
    loop = json.loads((Path(cell) / "loop" / "loop.json").read_bytes())
    return seeded_collect(d, cell, ws) if loop.get("seed") else ORIGINAL_COLLECT(d, cell, ws)


def main(argv=None):
    if sha(lfs_i.__file__) != LFS_I_SHA or sha(base.__file__) != LFS_W8_SHA:
        raise SystemExit("lfs_i.py / lfs_w8.py beside this file differ from the bytes this wrapper was checked against")
    base.collect = collect      # process-local; lfs_i.collect_full calls base.collect
    return lfs_i.main(argv)


if __name__ == "__main__":
    raise SystemExit(main())
