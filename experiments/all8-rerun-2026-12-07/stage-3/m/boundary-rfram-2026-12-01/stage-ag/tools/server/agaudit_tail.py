

# --- Stage AG extension (appended by ag_g.py in place of audit_cell.py's own __main__ block) -------------------------
# The retries of the later batches (child/retry after a productive stock child, batch<n>/retry): each re-derived
# exactly as audit_cell.py re-derives root/retry, on that run (serv_global.checked of the run, every stored certificate
# re-verified, helpers and p_script re-derived and compared with the on-disk script, the retained run re-read, rosters,
# target outcomes from its native events, whole_case_proved), reported under the controller's stage label. Read only.
# The stock audit (root) and its audit_ok are not touched; a failed check here only withholds credit from that retry.

def ag_audit(cell, runs):
    from civ import serv_cti as cti
    from civ import serv_global as g
    from civ import serv_hierarchy as h

    a = Audit()
    cell = Path(cell).resolve()
    api = g.request_api()
    for label, name in runs:
        out = cell / name

        def stage_retry(out=out, label=label):
            record, job = g.checked(out, api)
            ws = record["workspace"]
            kept = stored(out, "retry")
            if kept is None:
                return False
            helpers = []
            for i, cert in enumerate(kept["certificates"], 1):
                identity = g.verify_certificate(job, ws, cert, api)
                helpers.append({"assume": f"civ_gh_cert_{i}", "expression": identity["expression"],
                                "helper_key": cert["helper_key"], "kind": cert["kind"]})
            script = g.p_script(job, helpers)
            on_disk = (out / "retry" / "script.tcl").read_bytes()
            result, manifest = cti.reread(out / "retry")
            # all-8 (stage-3): re-derived against the run's declared consumer width, as serv_global.retry does; a
            # retry not declared at 8 is a problem here (no credit from it)
            jobs = g.c_jobs(record)
            problems, version = g.connected_checks(result, manifest, out / "retry" / "script.tcl",
                                                   g.label(job, "retry"), jobs=jobs)
            if jobs != 8:
                problems.append(f"all-8: the run declares consumer_jobs {jobs!r}, not 8")
            events = result.get("events") or []
            problems += cti.roster_problems(events, list(h.TARGETS.values()),
                                            list(h.ASSUMPTIONS) + [cti.embedded(x["assume"]) for x in helpers])
            targets = g.target_outcomes(events, problems, "proved_under_certified_h")
            whole = not problems and all(t["outcome"] == "proved_under_certified_h" for t in targets.values())
            agree = (helpers == kept["helpers"] and sha(script) == sha(on_disk) and result["run_id"] == kept["run_id"]
                     and targets_of({"targets": targets}) == targets_of(kept) and whole == kept["whole_case_proved"])
            a.report["stages"][label] = {
                "run": name, "run_id": result["run_id"], "targets": targets_of({"targets": targets}),
                "problems": problems, "whole_case_proved": whole,
                "certificate_kinds": [c["kind"] for c in kept["certificates"]],
                "helper_keys": [c["helper_key"] for c in kept["certificates"]], "script_sha256": sha(on_disk),
                "script_rederived": sha(script) == sha(on_disk), "stored_agrees": agree}
            return agree
        a.check(f"{label}_rederived", stage_retry)
    return a.done()


if __name__ == "__main__":
    print(json.dumps(ag_audit(sys.argv[1], json.loads(sys.argv[2])), indent=2, sort_keys=True, default=str))
