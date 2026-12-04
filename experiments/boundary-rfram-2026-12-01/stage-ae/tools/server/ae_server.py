"""Stage AE server-side tool (Python 3.9, no third-party imports). No model call anywhere.

Stage AE = the Stage U concurrent cell (global helper learning + rf_ram contract learner, BH final on the connected
design and M2 final on the rf_ram cut at the moment helper learning ends) plus two new parts, both run here:

  reprove  the re-proof of the reused rf_ram_if contract set (the BGE-case set; the ADD-case set for case BGE) in this
           case's own rf_ram_if provider scope: the seeded cell's own steps, unchanged, at pin 2081ff8 (worktree
           rfram-stagex-2081ff8): `civ.serv_hierarchy_native start --boundary rf_ram_if ... --engine-jobs 8` (the
           seeded cell's start command), `civ.serv_bc_loop init` with the seeded cell's flags and --seed-contracts,
           then, in process, Loop.seed_step(launch=True): the loop's own seed proof (batches of three, one provider
           phase each, in order), i.e. exactly what the seeded cell's first `step` runs before its first consumer.
           Nothing else of the loop is run (no consumer, no model). Then `serv_bc_loop status` re-derives it.
  build3   the third final's script: the cell's M2 rf_ram cut final script (copied byte for byte from the M2 final's
           own cut/script.tcl as soon as it is written) with exactly Stage AD's two changes, made by Stage AD's own
           code imported unchanged (ad_server.render_seeds + ad_server.derive, sha256 pinned): the four cut lines
           and the contract block, which here holds ONLY the laws re-proved by this cell's `reprove`. Helper lines,
           load line, limit, stamps: unchanged (derive refuses otherwise). The imported-helper record derive checks
           the helper lines against is the M2 waiter's own rl_imports verification (passed on stdin), written as
           ref/result.json because the M2 final's own result.json exists only at its end; the reader re-checks it
           against that result.json afterwards.
  collect3 the third final's call record, read by Stage AD's ad_server.one_call (unchanged), plus the absolute
           determination epochs (prove_start epoch + seconds) so the reader can put them on the case clock.
  probe    zero Jasper: pinned files, seed files, both worktrees, Stage AD template rendering for both seed sources.

Areas: $A/stage-ae/{reprove,thirds,calls,logs}; with --rehearsal: $A/stage-ae/rehearsal/{reprove,thirds,calls}.
Usage (on an EDA host):
  cd <2081ff8 worktree> && source cadencerc; python3 -B ae_server.py reprove --cell ae-r-<case>-5 --case <case>
  python3 -I ae_server.py build3 --cell ae-if-<case>-5 --case <case> --draw 5 --m2-script P --limit L --offset O
                                 --dispatch-m2 D --reprove <server reprove.json>   < rl_imports stdout
  python3 -I ae_server.py collect3 --cell ae-if-<case>-5
  python3 -I ae_server.py probe
"""
import hashlib, json, os, re, shutil, socket, subprocess, sys, time
from pathlib import Path

try:
    FP = os.environ.get("CIV_SITE_ROOT") or open(os.path.expanduser("~/.civ_site_root")).read().strip()
except OSError:
    FP = ""
if not FP.startswith("/"):
    raise SystemExit("set CIV_SITE_ROOT (or ~/.civ_site_root) to the absolute project root on the hosts")
A = FP + "/artifacts/boundary-rfram-20261201"
AE = A + "/stage-ae"
WT_SEED = FP + "/worktrees/rfram-stagex-2081ff8"
SEED_COMMIT = "2081ff82f6cc303b6fbf530afcd8d85e91f323f7"
RUN_WT = FP + "/worktrees/boundary-rfram-20261201"
PINS = {  # imported unchanged; refused if any differs
    A + "/stage-ad/tools/ad_server.py": "eb86b5401c110d9f38392562784a79aa0fa9c90f8c4b25504549f510e877cc1b",
    A + "/stage-aa/tools/aa_server.py": "969d90985adb7cb20fca16799527eec29d4aa26da0938c41edc41534bb1eadc8",
    A + "/stage-aa/tools/t2run.sh": "ee8b22c251535eddb52c9f68ff37f5665eee5b7c9ddd02896018a961ee4acc56",
}
DRIVER = {"add": "rd", "xori": "rd", "srai": "rd", "bge": "pc", "jalr": "pc", "sw": "pc",
          "andi": "rd", "sb": "pc", "slt": "rd"}       # ri_local.DRIVER + Stage U NEW (the seeded cells' table)
# The seeded BC cell's init flags (stage-x rx-bc-*-rcasfs-* ssh/003-init.command.json), minus --loop/--job/--ws
INIT_FLAGS = ["--enable-capture", "--enable-hist", "--max-c-rounds", "4", "--divergence-report",
              "--divergence-relevance", "--relevance-admission", "--scope-sources", "--divergence-feedback-inputs"]
ENGINE_JOBS = 8


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def shs(s):
    return hashlib.sha256(s.encode()).hexdigest()


def utc():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def pin_problems():
    return ["%s sha256 %s != pinned %s" % (p, sha(p)[:16], v[:16]) for p, v in PINS.items()
            if not os.path.isfile(p) or sha(p) != v]


def imports():
    bad = pin_problems()
    if bad:
        raise SystemExit("ae_server refused: %s" % bad)
    sys.path.insert(0, A + "/stage-ad/tools")
    import ad_server  # noqa: E402  (imports aa_server itself, read only)
    return ad_server


def area(rehearsal):
    return AE + ("/rehearsal" if rehearsal else "")


def gate_count():
    try:
        return len([n for n in os.listdir(FP + "/.jasper-run-slots") if not n.startswith(".")])
    except OSError:
        return None


def load1():
    return open("/proc/loadavg").read().split()[0]


def git_state(wt):
    head = subprocess.run(["git", "-C", wt, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    dirty = subprocess.run(["git", "-C", wt, "status", "--porcelain"], capture_output=True, text=True).stdout
    return {"head": head, "clean": dirty == ""}


def seed_for(ad, case):
    src = ad.src_for(case)
    path, want = ad.SEEDS[src]
    got = sha(path)
    if got != want:
        raise SystemExit("seed file %s sha256 %s != registered %s" % (path, got, want))
    return src, path, got


# --- reprove -----------------------------------------------------------------------------------------------------

def reprove(cell, case, rehearsal):
    ad = imports()
    if case not in DRIVER:
        raise SystemExit("unknown case")
    src, seed_path, seed_sha = seed_for(ad, case)
    D = Path(area(rehearsal), "reprove", cell)
    D.parent.mkdir(parents=True, exist_ok=True)
    D.mkdir()                                                     # exclusive: never rerun
    rec = {"schema": "stage-ae-reprove-1", "cell": cell, "case": case, "rehearsal": rehearsal,
           "host": socket.gethostname(), "load_start": load1(), "gate_start": gate_count(),
           "seed_source": src, "seed_file": seed_path, "seed_sha256": seed_sha, "worktree": WT_SEED,
           "tool_sha256": sha(__file__), "start_epoch": time.time(), "start_utc": utc(), "steps": {}}
    st = git_state(WT_SEED)
    rec["worktree_state"] = st
    problems = []
    if st != {"head": SEED_COMMIT, "clean": True}:
        problems.append("seed worktree is not %s clean: %s" % (SEED_COMMIT[:7], st))
    env = dict(os.environ, PYTHONPATH=".:src", CIV_WORKSPACE_ROOT=FP, PYTHONDONTWRITEBYTECODE="1")
    job, loopd = str(D / "job"), str(D / "loop")
    cmds = [("start", ["python3", "-m", "civ.serv_hierarchy_native", "start", "--case", "serv_insn_" + case,
                       "--boundary", "rf_ram_if", "--serv-cill-exp", FP + "/references/cill-exp", "--job", job,
                       "--workspace-root", FP, "--driving-property", DRIVER[case], "--engine-jobs", str(ENGINE_JOBS)]),
            ("init", ["python3", "-m", "civ.serv_bc_loop", "init", "--loop", loopd, "--job", job,
                      "--workspace-root", FP] + INIT_FLAGS + ["--seed-contracts", seed_path])]
    for name, argv in cmds:
        if problems:
            break
        t = time.time()
        r = subprocess.run(argv, cwd=WT_SEED, env=env, capture_output=True, text=True)
        (D / ("%s.stdout" % name)).write_text(r.stdout)
        (D / ("%s.stderr" % name)).write_text(r.stderr)
        rec["steps"][name] = {"argv": argv, "returncode": r.returncode, "seconds": time.time() - t,
                              "start_epoch": t}
        if r.returncode:
            problems.append("%s rc %s: %s" % (name, r.returncode, r.stderr[-400:]))
    if not problems:
        t = time.time()
        try:
            os.chdir(WT_SEED)
            sys.path.insert(0, WT_SEED + "/src")
            os.environ.update(CIV_WORKSPACE_ROOT=FP)
            from civ import serv_bc_loop as m  # noqa: E402  (pinned worktree, unchanged)
            loop = m.Loop(Path(loopd), None, FP)
            loop.load()
            loop.seed_step(True)                 # the loop's own seed proof: every batch, in order, then the summary
            rec["steps"]["seed_step"] = {"call": "serv_bc_loop.Loop(loop, None, ws).load(); .seed_step(True)",
                                         "seconds": time.time() - t, "start_epoch": t, "ok": True}
        except Exception as e:                   # recorded, never retried
            rec["steps"]["seed_step"] = {"seconds": time.time() - t, "start_epoch": t, "ok": False,
                                         "error": "%s: %s" % (type(e).__name__, e)}
            problems.append("seed_step: %s: %s" % (type(e).__name__, e))
    rec["end_epoch"] = time.time()
    rec["end_utc"] = utc()
    rec["seconds"] = rec["end_epoch"] - rec["start_epoch"]
    if not problems:
        t = time.time()
        r = subprocess.run(["python3", "-m", "civ.serv_bc_loop", "status", "--loop", loopd, "--workspace-root", FP],
                           cwd=WT_SEED, env=env, capture_output=True, text=True)
        (D / "status.stdout").write_text(r.stdout)
        rec["steps"]["status"] = {"returncode": r.returncode, "seconds": time.time() - t}
        try:
            status = json.loads(r.stdout)
        except ValueError:
            status = {}
        data = json.loads((D / "loop" / "loop.json").read_text())
        seed = data.get("seed") or {}
        summary = seed.get("summary")
        calls = [c for c in status.get("native_calls") or [] if c.get("kind") == "seed_provider"]
        jobs = []
        for c in calls:
            man = Path(FP, "artifacts", "runs", c.get("run_id") or "-", "manifest.json")
            mj = json.loads(man.read_text()) if man.is_file() else {}
            jobs.append({"run_id": c.get("run_id"), "seconds": c.get("seconds"), "engine_jobs": mj.get("engine_jobs"),
                         "outcome": mj.get("outcome")})
        rec.update(batches=len(seed.get("batches") or []), providers=seed.get("providers"), provider_calls=jobs,
                   status_action={k: status.get(k) for k in ("status", "action", "stage", "reason", "round")},
                   admitted=[{"name": a["name"], "batch": a.get("batch")} for a in (summary or {}).get("admitted", [])],
                   dropped=[{"name": d["name"], "batch": d.get("batch"), "verdict": d.get("verdict")}
                            for d in (summary or {}).get("dropped", [])])
        if r.returncode:
            problems.append("status rc %s" % r.returncode)
        if summary is None:
            problems.append("no seed summary")
        if len(calls) != rec["batches"] or not calls:
            problems.append("seed provider calls %d != batches %d" % (len(calls), rec["batches"]))
        if any(j["engine_jobs"] != ENGINE_JOBS for j in jobs):
            problems.append("a seed provider run is not at %d engine jobs: %s" % (ENGINE_JOBS, jobs))
    rec["load_end"], rec["gate_end"] = load1(), gate_count()
    rec["problems"], rec["valid"] = problems, not problems
    with open(str(D / "reprove.json"), "x") as f:
        f.write(json.dumps(rec, indent=1, sort_keys=True) + "\n")
    print(json.dumps(rec, indent=1, sort_keys=True))
    return 0 if rec["valid"] else 2


# --- build3 ------------------------------------------------------------------------------------------------------

def civ_tcl_constant(ad):
    vals = sorted(set(r["cut"]["stored_civ_tcl_sha256"] for r in ad.load_aa()["case_draws"]))
    if len(vals) != 1:
        raise SystemExit("Stage AA inventory does not hold one civ.tcl sha256")
    return vals[0]


def subset_seed(seed, keep):
    """Stage AD's rendered seed block restricted to the laws re-proved here (seed order kept)."""
    block, names = [], []
    b = seed["block"]
    for i in range(0, len(b), 2):
        name = seed["names"][i // 2]
        if not b[i].startswith("assume -name %s {" % name):
            raise SystemExit("seed block out of order at %s" % name)
        if name in keep:
            block += [b[i], b[i + 1]]
            names.append(name)
    return dict(seed, block=block, names=names, contracts=[c for c in seed["contracts"] if c["name"] in keep],
                block_sha256=shs("".join(block)))


def build3(a, rehearsal):
    ad = imports()
    case, cell = a["case"], a["cell"]
    verified = json.loads(sys.stdin.read())
    rp = json.loads(Path(a["reprove"]).read_text())
    src, seed_path, seed_sha = seed_for(ad, case)
    problems = []
    if not rp.get("valid"):
        problems.append("the reprove record is not valid: %s" % rp.get("problems"))
    if rp.get("case") != case or rp.get("seed_sha256") != seed_sha:
        problems.append("the reprove record is not this case / seed")
    if problems:
        print(json.dumps({"refused": problems}, indent=1))
        return 2
    seed = dict(ad.render_seeds(src), src=src)
    admitted = ["civ_hc_" + x["name"] for x in rp["admitted"]]
    if set(admitted) - set(seed["names"]):
        raise SystemExit("re-proved names not in the seed file: %s" % sorted(set(admitted) - set(seed["names"])))
    seed2 = subset_seed(seed, set(admitted))
    m2 = Path(a["m2_script"])
    text = m2.read_text()
    if not text.endswith("\n") or len(re.findall(r"^set civ_reason \[prove ", text, re.M)) != 1:
        raise SystemExit("the M2 script is incomplete")
    T = Path(area(rehearsal), "thirds", cell)
    T.parent.mkdir(parents=True, exist_ok=True)
    T.mkdir()                                                     # exclusive
    ref = T / "ref" / "cut" / "script.tcl"
    ref.parent.mkdir(parents=True)
    ref.write_text(text)
    if sha(ref) != shs(text) or sha(m2) != shs(text):
        raise SystemExit("the M2 script changed while it was copied")
    (T / "ref" / "result.json").write_text(json.dumps({
        "imports": {"verified": verified, "offset_seconds": float(a["offset"])},
        "stage_ae_note": "constructed by ae_server.py build3 from the M2 waiter's own rl_imports verification and "
                         "offset at dispatch; the M2 final writes its result.json only at its end"},
        indent=1, sort_keys=True) + "\n")
    load = re.match(r'source "([^"]+)"', text).group(1)
    row = {"case_draw": "%s-%s" % (case, a["draw"]),
           "cut": {"script": str(ref), "script_sha256": sha(ref), "load_tcl": load, "load_tcl_sha256": sha(load),
                   "limit": int(a["limit"]), "stored_watchdog_s": int(a["limit"]) + 120,
                   "stored_civ_tcl_sha256": civ_tcl_constant(ad), "stored_times": None}}
    try:
        plan, new, diff = ad.derive(row, seed2, True, "stage-ae-thirds")
    except ValueError as e:
        (T / "refused.json").write_text(json.dumps({"refused": str(e)}, indent=1) + "\n")
        print(json.dumps({"refused": ["derive: %s" % e]}, indent=1))
        return 2
    internal = plan["helpers_name_cut_instance_signals"]
    plan.update(
        schema="stage-ae-third-1", set_id=cell, tag="%s-a1" % cell, script=str(T / "script.tcl"),
        group=ad.GROUPS["internal"]["marker"] if internal else "primary (no helper names rf_ram_if internals)",
        internal_naming=bool(internal), internal_helper_names=list(internal),
        stage_ae={"cell": cell, "case": case, "draw": int(a["draw"]), "rehearsal": rehearsal,
                  "m2_script": str(m2), "m2_script_sha256": sha(ref), "limit_s": int(a["limit"]),
                  "m2_offset": float(a["offset"]), "m2_dispatch": float(a["dispatch_m2"]),
                  "reprove": a["reprove"], "reprove_sha256": sha(a["reprove"]),
                  "reprove_admitted": admitted, "reprove_dropped": [d["name"] for d in rp.get("dropped", [])],
                  "seed_laws_in_file": len(seed["names"]), "seed_laws_used": len(seed2["names"]),
                  "verified_imports": [i["assume"] for i in verified.get("imported", [])],
                  "built_utc": utc(), "built_host": socket.gethostname(), "tool_sha256": sha(__file__),
                  "ad_server_sha256": sha(ad.__file__), "aa_server_sha256": sha(ad.aa_server.__file__),
                  "derive": "ad_server.derive(row, seed restricted to re-proved laws, allow_internal=True)"})
    (T / "script.tcl").write_text(new)
    (T / "script.diff").write_text(diff)
    if sha(T / "script.tcl") != plan["script_sha256"]:
        raise SystemExit("written script sha256 differs")
    with open(str(T / "plan.json"), "x") as f:
        f.write(json.dumps(plan, indent=1, sort_keys=True) + "\n")
    out = {k: plan[k] for k in ("set_id", "tag", "script", "script_sha256", "limit_s", "watchdog_s", "helper_names",
                                "seed_names", "diff_removed", "diff_added", "diff_check", "internal_naming",
                                "internal_helper_names", "removed_contracts")}
    out["ok"] = True
    print(json.dumps(out, indent=1, sort_keys=True))
    return 0


# --- collect3 ----------------------------------------------------------------------------------------------------

def collect3(cell, rehearsal):
    ad = imports()
    T = Path(area(rehearsal), "thirds", cell)
    plan = json.loads((T / "plan.json").read_text())
    ad.AD = area(rehearsal)                                      # one_call reads <AD>/calls (this process only)
    head = ad.load_aa()["run_worktree_head"]
    out = {"cell": cell, "plan": str(T / "plan.json"), "tag": plan["tag"]}
    if not os.path.exists("%s/calls/%s.call.started" % (ad.AD, plan["tag"])):
        out["state"] = "not started"
        print(json.dumps(out, indent=1, sort_keys=True))
        return 0
    r = ad.one_call(plan["tag"], plan, head)
    meta = r.get("time_meta") or {}
    ps = meta.get("prove_start_epoch_ms")
    if ps is not None and r.get("times"):
        r["determined_epoch"] = {k: (None if v.get("s") is None else ps / 1000.0 + v["s"]) for k, v in r["times"].items()}
    out.update(r)
    print(json.dumps(out, indent=1, sort_keys=True, default=str))
    return 0


# --- probe -------------------------------------------------------------------------------------------------------

def probe():
    out = {"pins": pin_problems(), "host": socket.gethostname(), "load": load1(), "gate": gate_count()}
    ad = imports()
    out["seeds"] = {s: (p, sha(p) == v) for s, (p, v) in ad.SEEDS.items()}
    out["seed_worktree"] = git_state(WT_SEED)
    out["run_worktree"] = git_state(RUN_WT)
    out["aa_run_worktree_head"] = ad.load_aa()["run_worktree_head"]
    out["civ_tcl"] = civ_tcl_constant(ad)
    for s in ("bge", "add"):
        r = ad.render_seeds(s)
        out["render_" + s] = {"laws": len(r["names"]), "block_sha256": r["block_sha256"][:16],
                              "templates": len(r["template_finals"])}
    out["ok"] = (not out["pins"] and all(v[1] for v in out["seeds"].values())
                 and out["seed_worktree"] == {"head": SEED_COMMIT, "clean": True}
                 and out["run_worktree"] == {"head": out["aa_run_worktree_head"], "clean": True})
    print(json.dumps(out, indent=1, sort_keys=True))
    return 0 if out["ok"] else 2


def opts(argv):
    o, i = {}, 0
    while i < len(argv):
        if argv[i].startswith("--"):
            k = argv[i][2:].replace("-", "_")
            if i + 1 < len(argv) and not argv[i + 1].startswith("--"):
                o[k] = argv[i + 1]
                i += 2
                continue
            o[k] = True
        i += 1
    return o


if __name__ == "__main__":
    cmd, o = sys.argv[1], opts(sys.argv[2:])
    reh = bool(o.get("rehearsal"))
    for k in ("cell",):
        if cmd != "probe" and not re.fullmatch(r"ae-(r|if)-[a-z]+-(5|rh\d)", o.get(k, "")):
            sys.exit("--cell ae-r-<case>-5 | ae-if-<case>-5 (rehearsal ids: ...-rh<k>)")
    if cmd != "probe" and o["cell"].endswith(tuple("rh%d" % k for k in range(10))) != reh:
        sys.exit("rehearsal ids (-rh<k>) only with --rehearsal, and --rehearsal only with them")
    if cmd == "reprove":
        sys.exit(reprove(o["cell"], o["case"], reh))
    elif cmd == "build3":
        sys.exit(build3(o, reh))
    elif cmd == "collect3":
        sys.exit(collect3(o["cell"], reh))
    elif cmd == "probe":
        sys.exit(probe())
    sys.exit("unknown command")
