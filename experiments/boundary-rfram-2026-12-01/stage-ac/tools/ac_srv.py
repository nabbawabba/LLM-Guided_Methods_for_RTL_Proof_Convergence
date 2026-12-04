"""Stage AC server tool (no model). Runs on an EDA host against the pinned worktree rfram-stagex-aab12d1.

    python3 -B ac_srv.py prep                 # fresh target jobs (the loop's start command), refusal checks
    python3 -B ac_srv.py sets                 # the six source sets from the stored finals, refusal checks
    python3 -B ac_srv.py control              # SW sanity control (script renders, no Jasper)
    python3 -B ac_srv.py pair SRC TGT         # (a) re-certification, (b) consumer screen + replays
    python3 -B ac_srv.py lane SRC:TGT ...     # pairs one after another (one Jasper call at a time)

Outputs only under $A/stage-ac/. Stored cells, finals and the worktree are read only.
"""
import glob
import json
import os
import subprocess
import sys
import time
from pathlib import Path

try:
    SITE_ROOT = os.environ.get("CIV_SITE_ROOT") or open(os.path.expanduser("~/.civ_site_root")).read().strip()
except OSError:
    SITE_ROOT = ""
if not SITE_ROOT.startswith("/"):
    raise SystemExit("set CIV_SITE_ROOT (or ~/.civ_site_root) to the absolute project root on the hosts")
FP = Path(SITE_ROOT)
WT = FP / "worktrees/rfram-stagex-aab12d1"
PIN = "aab12d1"
A = FP / "artifacts/boundary-rfram-20261201"
AC = A / "stage-ac"
GATE = FP / ".jasper-run-slots"
MAX_SLOTS = 7
CASES = {c: f"serv_insn_{c}" for c in ("add", "xori", "srai", "jalr", "sw", "bge", "andi", "sb", "slt")}
STORED = ("add", "xori", "srai", "jalr", "sw", "bge")
SOURCES = ("add", "xori", "jalr", "sw", "bge", "srai")
RV_TOOLS = FP / "research-notes/workspace/boundary-rfram-2026-12-01/stage-v/tools"


def cell(c):
    return f"rx-bc-{c}-rcasf-n10-1"


def log(*a):
    print(time.strftime("%Y-%m-%dT%H:%M:%S%z"), *a, flush=True)


def slots():
    return sum(1 for x in os.listdir(GATE) if not x.startswith("."))


def wait_gate():
    while True:
        s = slots()
        if s <= MAX_SLOTS:
            return s
        log(f"shared gate {s} entries, waiting 30 s")
        time.sleep(30)


def stamp(extra=None):
    return dict({"host": os.uname().nodename, "load1": os.getloadavg()[0],
                 "date": time.strftime("%Y-%m-%dT%H:%M:%S%z")}, **(extra or {}))


def boot():
    head = subprocess.run(["git", "-C", str(WT), "rev-parse", "--short=7", "HEAD"], capture_output=True, text=True,
                          check=True).stdout.strip()
    dirty = subprocess.run(["git", "-C", str(WT), "status", "--porcelain", "--untracked-files=no"],
                           capture_output=True, text=True, check=True).stdout.strip()
    if head != PIN or dirty:
        sys.exit(f"worktree at {head} dirty={bool(dirty)}, not {PIN}")
    sys.path[:0] = [str(WT / "src"), str(WT)]
    os.environ.setdefault("CIV_WORKSPACE_ROOT", str(FP))
    from civ import runner, experiments
    from civ import serv_hierarchy as h
    from civ import serv_hierarchy_native as n
    return runner, experiments, h, n


def job_of(c):
    return AC / "jobs" / c / "job"


# ---------------------------------------------------------------------------------------------------------------
def prep():
    out = {"cases": {}}
    for c, cid in CASES.items():
        job = job_of(c)
        row = {"case_id": cid}
        if not job.exists():
            drive = json.loads((A / "stage-x/cells" / cell(c) / "job/job.json").read_text())["driving_property"] \
                if c in STORED else "rd"
            job.parent.mkdir(parents=True, exist_ok=True)
            argv = ["python3", "-m", "civ.serv_hierarchy_native", "start", "--case", cid, "--boundary", "rf_ram_if",
                    "--serv-cill-exp", str(FP / "references/cill-exp"), "--job", str(job),
                    "--workspace-root", str(FP), "--driving-property", drive, "--engine-jobs", "8"]
            done = subprocess.run(argv, cwd=str(WT), capture_output=True, text=True,
                                  env=dict(os.environ, PYTHONPATH=".:src"))
            row.update(argv=argv, returncode=done.returncode, stdout=done.stdout[-2000:], stderr=done.stderr[-2000:])
        if (job / "job.json").exists():
            rec = json.loads((job / "job.json").read_text())
            row["job"] = rec
            if c in STORED:
                sj = A / "stage-x/cells" / cell(c) / "job"
                srec = json.loads((sj / "job.json").read_text())
                row["same_job_record"] = {k: rec.get(k) == srec.get(k) for k in srec}
                mine, theirs = sorted(p.name for p in (job / "prepared").iterdir()), \
                    sorted(p.name for p in (sj / "prepared").iterdir())
                row["same_prepared_files"] = mine == theirs and all(
                    (job / "prepared" / f).read_bytes() == (sj / "prepared" / f).read_bytes() for f in mine)
                row["ok"] = all(row["same_job_record"].values()) and row["same_prepared_files"]
            else:
                row["ok"] = rec.get("boundary") == "rf_ram_if" and rec.get("engine_jobs") == 8
        else:
            row["ok"] = False
        out["cases"][c] = row
        log(c, "ok" if row["ok"] else "NOT OK")
    (AC / "prep.json").write_text(json.dumps(out, indent=1) + "\n")


def sets():
    runner, experiments, h, n = boot()
    (AC / "sets").mkdir(exist_ok=True)
    summary = {}
    for src in SOURCES:
        finals = glob.glob(str(A / "stage-x/finals" / f"{cell(src)}-cut-*"))
        problems = []
        if len(finals) != 1:
            raise SystemExit(f"{src}: {len(finals)} finals")
        fin = Path(finals[0])
        res = json.loads((fin / "result.json").read_text())
        contracts = res["mapping"]["contracts"]
        script = (fin / "cut/script.tcl").read_text().splitlines()
        stored = [x for x in script if x.startswith("assume -name civ_hc_")]
        rendered = [f"assume -name {c['assume']} {{{c['consumer_expression']}}}" for c in contracts]
        if stored != rendered:
            problems.append("rendered assume lines differ from the final script's civ_hc lines")
        job = A / "stage-x/cells" / cell(src) / "job"
        boundary = n.boundary_of(job)
        for c in contracts:
            if c["assume"] != f"civ_hc_{c['name']}":
                problems.append(f"{c['name']}: assume name")
            bound = h.bind(c["expression"], boundary, "consumer", c.get("shape"))
            if bound != c["consumer_expression"]:
                problems.append(f"{c['name']}: bind differs from consumer_expression")
            prec = json.loads((Path(c["provider_phase"]) / "record.json").read_text())
            if c["name"] not in [x["name"] for x in prec.get("certified", [])]:
                problems.append(f"{c['name']}: not certified by its provider phase")
            if f"assert -name civ_hp_{c['name']} {{{bound}}}" not in \
                    (Path(c["provider_phase"]) / "script.tcl").read_text().splitlines():
                problems.append(f"{c['name']}: bound assert line not in its stored provider script")
        admitted = set()
        for f in glob.glob(str(A / "stage-x/cells" / cell(src) / "loop/contracts/round-*-admitted.json")):
            admitted |= {e["name"] for e in json.loads(Path(f).read_text()).get("contracts", [])}
        names = [c["name"] for c in contracts]
        row = {"source": src, "cell": cell(src), "final": str(fin), "n": len(contracts), "names": names,
               "admitted_union": sorted(admitted), "all_admitted_in_set": sorted(admitted) == sorted(names),
               "converged_in_own_case": src != "srai", "problems": problems, "contracts": contracts,
               "final_script_civ_hc_lines": stored}
        (AC / "sets" / f"{src}.json").write_text(json.dumps(row, indent=1) + "\n")
        summary[src] = {k: row[k] for k in ("n", "all_admitted_in_set", "problems")}
        log(src, row["n"], "laws; problems", problems, "admitted==set", row["all_admitted_in_set"])
    (AC / "sets" / "summary.json").write_text(json.dumps(summary, indent=1) + "\n")


def control():
    runner, experiments, h, n = boot()
    sj = A / "stage-x/cells" / cell("sw") / "job"
    boundary = n.boundary_of(sj)
    sset = json.loads((AC / "sets/sw.json").read_text())["contracts"]
    names = sorted(c["name"] for c in sset)
    clean = []
    for d in sorted((sj / "phases").glob("consumer-*")):
        rec = json.loads((d / "record.json").read_text())
        if sorted(c["name"] for c in rec.get("contracts", [])) == names:
            clean.append((d, rec))
    out = {"stored_consumers_with_all_8": [str(d) for d, _ in clean]}
    d, rec = clean[0]
    out["stored_verdicts"] = {t: v["verdict"] for t, v in rec["targets"].items()}
    out["record_contracts_equal_final_mapping"] = rec["contracts"] == sset
    stored_bytes = (d / "script.tcl").read_bytes()
    r1 = n.consumer_script(sj, boundary, sset)
    out["stored_job_render_identical"] = r1 == stored_bytes
    r2 = n.consumer_script(job_of("sw"), boundary, sset)
    a, b = stored_bytes.decode().splitlines(), r2.decode().splitlines()
    out["fresh_job_render_line_counts"] = [len(a), len(b)]
    out["fresh_job_render_differing_lines"] = [(i + 1, x, y) for i, (x, y) in enumerate(zip(a, b)) if x != y]
    # one stored provider script of the SW cell, re-rendered from its stored contracts
    pdir = sorted((sj / "phases").glob("provider-*"))[0]
    pc = json.loads((pdir / "contracts.json").read_text())["contracts"]
    sup, _ = n.parse_contracts({"contracts": pc}, boundary)
    out["provider_phase"] = str(pdir)
    out["provider_stored_job_render_identical"] = n.behind_cut_script(sj, boundary, sup) == (pdir / "script.tcl").read_bytes()
    pa = (pdir / "script.tcl").read_text().splitlines()
    pb = n.behind_cut_script(job_of("sw"), boundary, sup).decode().splitlines()
    out["provider_fresh_job_differing_lines"] = [(i + 1, x, y) for i, (x, y) in enumerate(zip(pa, pb)) if x != y]
    (AC / "control.json").write_text(json.dumps(out, indent=1) + "\n")
    print(json.dumps(out, indent=1))


# ---------------------------------------------------------------------------------------------------------------
def pair(src, tgt, mods=None):
    runner, experiments, h, n = mods or boot()
    sys.path.insert(0, str(RV_TOOLS))
    import rv_rounds
    out_dir = AC / "pairs" / f"{src}-on-{tgt}"
    out_dir.mkdir(parents=True, exist_ok=False)
    job = job_of(tgt)
    boundary = n.boundary_of(job)
    n.load_case(job)
    sset = json.loads((AC / "sets" / f"{src}.json").read_text())
    contracts = sset["contracts"]
    res = {"source": src, "target": tgt, "n": len(contracts), "job": str(job), "calls": [], "problems": []}

    def save():
        (out_dir / "result.json").write_text(json.dumps(res, indent=1, default=str) + "\n")

    # (a) re-certification in the target's provider scope ----------------------------------------------------
    entries = [{"name": c["name"], "expression": c["expression"], **({"shape": c["shape"]} if c.get("shape") else {})}
               for c in contracts]
    script = n.behind_cut_script(job, boundary, entries)
    d = out_dir / "recert"
    d.mkdir()
    (d / "script.tcl").write_bytes(script)
    wd = 180 + 30 * max(0, len(entries) - 3)
    budget = n.phase_budget(job, "provider")
    s = wait_gate()
    row = stamp({"call": "recert", "gate_at_launch": s, "engine_jobs": budget["engine_jobs"], "watchdog": wd})
    t0 = time.time()
    r = runner.run(d / "script.tcl", n.phase_label(job, "provider") + "-stageac", timeout=wd,
                   jobs=budget["engine_jobs"], workspace_root=str(FP), queue_timeout=n.QUEUE_TIMEOUT_SECONDS)
    row.update(end=time.strftime("%Y-%m-%dT%H:%M:%S%z"), wall=round(time.time() - t0, 1), run_id=r["run_id"],
               outcome=r["outcome"], run_dir=r["run_dir"])
    res["calls"].append(row)
    full = json.loads((Path(r["run_dir"]) / "result.json").read_text())
    events = full.get("events") or []
    rec = {"valid": True, "problems": []}
    if r["outcome"] != "completed":
        rec["problems"].append(f"outcome {r['outcome']}")
    try:
        n.check_behind_cut_context(events, boundary)
    except Exception as exc:  # noqa: BLE001
        rec["problems"].append(f"context: {exc}")
    if not n.policy_ok(full, "provider"):
        rec["problems"].append("provider policy")
    rec["smoke"] = {e.get("property"): e.get("status") for e in events
                    if e.get("event") == "property" and e.get("query_kind") == "provider_smoke"}
    if len(rec["smoke"]) != 2 or any(v != "covered" for v in rec["smoke"].values()):
        rec["problems"].append(f"smoke {rec['smoke']}")
    rec["valid"] = not rec["problems"]
    laws = {}
    for c in entries:
        ev = [e for e in events if e.get("event") == "property" and e.get("query_kind") == "provider_contract"
              and e.get("property") in (f"civ_hp_{c['name']}", f"{n.NATIVE_TASK}::civ_hp_{c['name']}")]
        v = experiments.classify(ev[0]) if len(ev) == 1 else "missing"
        laws[c["name"]] = {"verdict": {"proven": "proved", "refuted": "failed"}.get(v, "undetermined"), "raw": v,
                           "engine_seconds": ev[0].get("time") if ev else None}
    rec["laws"] = laws
    rec["proved"] = sum(1 for x in laws.values() if x["verdict"] == "proved")
    rec["all_proved"] = rec["valid"] and rec["proved"] == len(entries)
    res["recert"] = rec
    save()
    log(f"{src}->{tgt} recert {rec['proved']}/{len(entries)} valid={rec['valid']}")
    if not rec["all_proved"]:
        res["consumer"] = None
        res["clean"] = None
        save()
        return res

    # (b) consumer screen: the loop's consumer script, whole source set, no helper ----------------------------
    cscript = n.consumer_script(job, boundary, contracts)
    s = wait_gate()
    row = stamp({"call": "consumer", "gate_at_launch": s})
    directory, result, call = n.run_phase(job, "consumer", cscript, "abstract_consumer_original_targets", str(FP))
    row.update(end=time.strftime("%Y-%m-%dT%H:%M:%S%z"), run_id=call["run_id"], outcome=call["outcome"],
               wall=call["elapsed_seconds_including_queue"], engine_jobs=call["engine_jobs"],
               limits=call["prove_limits_seconds"], watchdog=call["watchdog_seconds"], phase=str(directory))
    res["calls"].append(row)
    crec = {"phase": "consumer", "call": call, "boundary": boundary.key, "case_id": n.job_record(job)["case_id"],
            "contracts": contracts, "stage_ac": {"source": src, "source_cell": cell(src),
                                                 "note": "foreign learned set, stage-ac screen; never imported"}}
    try:
        crec.update(n.consumer_evidence(job, directory, str(FP), call, contracts))
    except (OSError, ValueError, KeyError) as exc:
        crec.update(usable=False, cut_valid=False, problems=[str(exc)], targets={}, whole_case_proved=False)
    n.write_new(directory / "record.json", n.json_bytes(crec))
    view = rv_rounds.consumer_view(directory)
    cons = {"phase": str(directory), "cut_valid": crec.get("cut_valid"), "usable": crec.get("usable"),
            "problems": crec.get("problems"), "targets": {}}
    for t in ("rd", "pc"):
        tv = (crec.get("targets") or {}).get(t) or {}
        cons["targets"][t] = {"verdict": tv.get("verdict"), "native_status": (tv.get("native") or {}).get("status"),
                              "native_time": (tv.get("native") or {}).get("time"),
                              "cex_class": ((view.get("targets") or {}).get(t) or {}).get("cex")}
    res["consumer"] = cons
    save()
    log(f"{src}->{tgt} consumer", {t: v["verdict"] for t, v in cons["targets"].items()})
    for t in ("rd", "pc"):
        if cons["targets"][t]["verdict"] != "abstract_cex_unresolved":
            continue
        s = wait_gate()
        row = stamp({"call": f"replay-{t}", "gate_at_launch": s})
        try:
            rdir, rrec = n.replay(job, str(FP), directory, t)
            cons["targets"][t]["replay"] = {"verdict": rrec.get("verdict"), "phase": str(rdir),
                                            "problems": rrec.get("problems"), "frames": rrec.get("frames")}
            row.update(run_id=(rrec.get("call") or {}).get("run_id"), outcome=(rrec.get("call") or {}).get("outcome"),
                       wall=(rrec.get("call") or {}).get("elapsed_seconds_including_queue"))
        except Exception as exc:  # noqa: BLE001  (a refused plan is recorded, never retried)
            cons["targets"][t]["replay"] = {"verdict": "unknown", "problems": [repr(exc)[:500]]}
        row["end"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
        res["calls"].append(row)
        save()
        log(f"{src}->{tgt} replay {t}", cons["targets"][t]["replay"]["verdict"])
    valid = bool(crec.get("cut_valid"))
    res["clean"] = (valid and all(v["verdict"] != "abstract_cex_unresolved" for v in cons["targets"].values())) \
        if valid else None
    save()
    return res


def lane(specs):
    mods = boot()
    log("lane start", specs)
    for spec in specs:
        src, tgt = spec.split(":")
        try:
            pair(src, tgt, mods)
        except Exception as exc:  # noqa: BLE001
            log(f"{spec} FAILED {exc!r}")
            try:
                p = AC / "pairs" / f"{src}-on-{tgt}" / "error.txt"
                p.write_text(repr(exc) + "\n")
            except OSError:
                pass
    log("lane done")


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "prep":
        prep()
    elif cmd == "sets":
        sets()
    elif cmd == "control":
        control()
    elif cmd == "pair":
        pair(sys.argv[2], sys.argv[3])
    elif cmd == "lane":
        lane(sys.argv[2:])
    else:
        raise SystemExit(__doc__)
