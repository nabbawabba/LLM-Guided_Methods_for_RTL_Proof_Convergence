"""Stage AA server-side reader (read-only on every stored record). Python 3.9, no third-party imports.

Usage (on an EDA host, `python3 -I aa_server.py <cmd> ...`):
  inventory --out <json>   build the inventory of stored BH (connected) and M2-con (cut) finals, stored
                           final-only times, exclusions, worktree comparison and the run queue.
                           Writes only <json> (created exclusively; refuses to overwrite).
  check --inv <json>       re-check every queued script and load.tcl sha256 against the inventory now.
  collect --inv <json>     read the repeat records under <area>/calls and print one JSON document.

Time sources (as Stage T4):
  cut final : final-only = cf_determined epoch_ms - cf_mark prove_start epoch_ms (in-script stamps).
  BH final  : final-only = verdict line seen - IPF036 seen (jg.log sidecar: stored Stage P/U stamps file,
              repeat t4watch.py jsonl), +-0.5 s polling.
"""
import glob, hashlib, json, os, re, sys
from pathlib import Path

try:
    FP = os.environ.get("CIV_SITE_ROOT") or open(os.path.expanduser("~/.civ_site_root")).read().strip()
except OSError:
    FP = ""
if not FP.startswith("/"):
    raise SystemExit("set CIV_SITE_ROOT (or ~/.civ_site_root) to the absolute project root on the hosts")
A = FP + "/artifacts/boundary-rfram-20261201"
AREA = A + "/stage-aa"
RUN_WT = FP + "/worktrees/boundary-rfram-20261201"
PROPS = ("o_rd_wdata_match", "o_pc_wdata_match")
SHORT = {"o_rd_wdata_match": "RD", "o_pc_wdata_match": "PC"}
V = re.compile(r'IPF05\d\): [\d.]+\.(\S+): The property "[^"]*(o_rd_wdata_match|o_pc_wdata_match)" '
               r'was (\w+) in ([\d.]+) s')

STAGE_P = ["add-1", "add-2", "add-3", "xori-1", "xori-2", "xori-3", "xori-4", "srai-1", "srai-2",
           "jalr-1", "jalr-2", "bge-1", "bge-2", "sw-1", "sw-2", "sw-3"]
STAGE_U = ["andi-1", "andi-2", "sb-1", "sb-2", "slt-1", "slt-2"]
# Registered exclusions known from the stage records (a final that did not run validly).
KNOWN_EXCLUDE = {
    "xori-3": "M2-con cell technically invalid (ssh transport failure 229 s after dispatch; Stage P amendment "
              "2026-12-02 02:56). Its cut final has server-side times but is informational only; the pair is "
              "not compared. Repeated in Stage P as xori-4, which is included.",
}
RUNNER_FILES = ("support/civ.tcl", "src/civ/runner.py", "src/civ/gate.py", "src/civ/__init__.py")


def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def tree_sha(d):
    h = hashlib.sha256()
    n = 0
    for p in sorted(Path(d).rglob("*")):
        if p.is_file():
            h.update(str(p.relative_to(d)).encode() + b"\0" + sha(p).encode() + b"\n")
            n += 1
    return h.hexdigest(), n


def jl(p):
    out = []
    with open(p, errors="replace") as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    out.append(json.loads(line))
                except ValueError:
                    pass
    return out


def cut_times(run_dir):
    """Final-only seconds per original from in-script stamps; status 'pending' if not determined."""
    ev = jl(Path(run_dir) / "events.jsonl")
    ps = [int(e["epoch_ms"]) for e in ev if e.get("event") == "cf_mark" and e.get("mark") == "prove_start"]
    pe = [e for e in ev if e.get("event") == "cf_mark" and e.get("mark") == "prove_end"]
    res = {k: {"s": None, "status": "pending"} for k in ("RD", "PC")}
    if not ps:
        return res, {"error": "no cf_mark prove_start"}
    for e in ev:
        if e.get("event") == "cf_determined":
            p = next((k for k in PROPS if k in str(e.get("property", ""))), None)
            if p and res[SHORT[p]]["s"] is None:
                res[SHORT[p]] = {"s": round((int(e["epoch_ms"]) - ps[0]) / 1000.0, 2), "status": e.get("status"),
                                 "engine": e.get("engine"), "engine_local": e.get("time")}
    meta = {"prove_start_epoch_ms": ps[0],
            "prove_end_s": round((int(pe[0]["epoch_ms"]) - ps[0]) / 1000.0, 2) if pe else None,
            "prove_end_result": pe[0].get("result") if pe else None}
    return res, meta


def bh_times(stamps):
    """Final-only seconds per original from a jg.log sidecar (stored detstamp file or t4watch jsonl)."""
    rows = jl(stamps)
    res = {k: {"s": None, "status": "pending"} for k in ("RD", "PC")}
    t36 = next((r["t"] for r in rows if r.get("event") == "log" and "IPF036" in r.get("line", "")), None)
    run = next((r.get("run_dir") for r in rows if r.get("event") == "run_dir"), None)
    end = next((r["t"] for r in rows if r.get("event") == "log" and "IPF059" in r.get("line", "")), None)
    if t36 is None:
        return res, {"error": "no IPF036 line", "run_dir": run}
    for r in rows:
        m = r.get("event") == "log" and V.search(r.get("line", ""))
        if m and res[SHORT[m.group(2)]]["s"] is None:
            res[SHORT[m.group(2)]] = {"s": round(r["t"] - t36, 2), "status": m.group(3), "engine": m.group(1),
                                      "engine_local": float(m.group(4))}
    return res, {"run_dir": run, "ipf036_t": t36, "completed_s": round(end - t36, 2) if end else None}


def script_facts(script):
    text = Path(script).read_text()
    lims = re.findall(r"^set_prove_time_limit (\d+)s$", text, re.M)
    src = re.match(r'source "([^"]+)"', text)
    proves = len(re.findall(r"^\s*(set \S+ \[)?prove ", text, re.M))
    load = src.group(1) if src else None
    f = {"script": script, "script_sha256": sha(script), "script_limit": int(lims[0]) if len(lims) == 1 else lims,
         "prove_calls": proves, "load_tcl": load}
    if load and os.path.isfile(load):
        f["load_tcl_sha256"] = sha(load)
        f["load_dir_tree_sha256"], f["load_dir_files"] = tree_sha(os.path.dirname(load))
    else:
        f["load_tcl_sha256"] = None
    return f


def runner_wt(run_dir):
    srcs = json.loads((Path(run_dir) / "sources.json").read_text())
    for k, v in srcs.items():
        m = re.match(re.escape(FP) + r"/worktrees/([^/]+)/support/civ\.tcl$", k)
        if m:
            return m.group(1), v
    return None, None


def final_record(kind, solve_dir, stamps=None):
    """kind bh|cut. solve_dir holds call.json and script.tcl."""
    call = json.loads((Path(solve_dir) / "call.json").read_text())
    script = str(Path(solve_dir) / "script.tcl")
    rec = {"kind": kind, "solve_dir": str(solve_dir)}
    rec.update(script_facts(script))
    rec["call_script_sha256"] = call.get("script_sha256")
    rec["stored_run_dir"] = call.get("run_dir")
    rec["stored_outcome"] = call.get("outcome")
    rec["stored_elapsed_s"] = call.get("elapsed_seconds_including_queue")
    rec["stored_watchdog_s"] = call.get("watchdog_seconds")
    rec["stored_engine_jobs"] = call.get("engine_jobs")
    rec["limit"] = call.get("prove_limit_seconds") if kind == "bh" else (call.get("prove_limits_seconds") or {}).get("consumer")
    run = call.get("run_dir")
    man = json.loads((Path(run) / "manifest.json").read_text())
    rec["stored_host"] = man.get("hostname")
    rec["stored_manifest_script"] = man.get("script")
    rec["stored_manifest_sha256"] = man.get("script_sha256")
    try:
        rec["stored_width_readback"] = (Path(run) / "width-readback.txt").read_text().strip().splitlines()
    except OSError:
        rec["stored_width_readback"] = None
    rec["stored_runner_worktree"], rec["stored_civ_tcl_sha256"] = runner_wt(run)
    if kind == "cut":
        rec["stored_times"], rec["stored_meta"] = cut_times(run)
    else:
        rec["stamps"] = stamps
        rec["stored_times"], rec["stored_meta"] = bh_times(stamps)
    return rec


def paths_for(cd):
    if cd in STAGE_P:
        g = "%s/stage-p/global/%s" % (A, cd)
        return ("P", "%s/rp-g-%s/final-shared/solve" % (g, cd), "%s/stamps/rp-g-%s-final-shared.jsonl" % (g, cd),
                sorted(glob.glob("%s/stage-p/finals-m2c/rp-c-%s-cut-*s/cut" % (A, cd))))
    g = "%s/stage-u/global/%s" % (A, cd)
    return ("U", "%s/ru-g-%s/final-shared/solve" % (g, cd), "%s/stamps/ru-g-%s-final-shared.jsonl" % (g, cd),
            sorted(glob.glob("%s/stage-u/con/finals-m2c/ru-c-%s-cut-*s/cut" % (A, cd))))


def worktree_compare(names):
    out = {}
    for w in sorted(n for n in names if n):
        row = {}
        for f in RUNNER_FILES:
            a, b = Path(FP, "worktrees", w, f), Path(RUN_WT, f)
            row[f] = {"stored_wt": sha(a) if a.is_file() else None, "run_wt": sha(b) if b.is_file() else None}
            row[f]["equal"] = row[f]["stored_wt"] == row[f]["run_wt"] and row[f]["run_wt"] is not None
        out[w] = {"files": row, "all_equal": all(v["equal"] for v in row.values())}
    return out


def problems(rec):
    p = []
    if rec["script_sha256"] != rec["call_script_sha256"]:
        p.append("script sha256 != stored call.json script_sha256")
    if rec["script_sha256"] != rec["stored_manifest_sha256"]:
        p.append("script sha256 != stored run manifest sha256")
    if rec["stored_manifest_script"] != rec["script"]:
        p.append("stored run manifest script path differs")
    if rec["script_limit"] != rec["limit"]:
        p.append("set_prove_time_limit in script != stored limit")
    if rec["prove_calls"] != 1:
        p.append("expected one prove call")
    if not rec.get("load_tcl_sha256"):
        p.append("load.tcl missing")
    if rec["stored_engine_jobs"] != 8:
        p.append("stored engine_jobs != 8")
    if rec["stored_outcome"] != "completed":
        p.append("stored outcome %s" % rec["stored_outcome"])
    if rec["stored_meta"].get("error"):
        p.append("stored time source: " + rec["stored_meta"]["error"])
    return p


def inventory(out):
    rows, excl, wts = [], [], set()
    for cd in STAGE_P + STAGE_U:
        stage, bh_dir, stamps, cuts = paths_for(cd)
        reason = KNOWN_EXCLUDE.get(cd)
        miss = []
        if not os.path.isfile(bh_dir + "/script.tcl") or not os.path.isfile(bh_dir + "/call.json"):
            miss.append("BH connected final missing or not dispatched")
        if not os.path.isfile(stamps):
            miss.append("BH stamps missing")
        if len(cuts) != 1 or not os.path.isfile(cuts[0] + "/script.tcl") or not os.path.isfile(cuts[0] + "/call.json"):
            miss.append("M2-con cut final missing, not dispatched or ambiguous (%d dirs)" % len(cuts))
        if reason or miss:
            excl.append({"case_draw": cd, "stage": stage, "reason": "; ".join(([reason] if reason else []) + miss)})
            continue
        bh = final_record("bh", bh_dir, stamps)
        cut = final_record("cut", cuts[0])
        wts.update([bh["stored_runner_worktree"], cut["stored_runner_worktree"]])
        pr = problems(bh) + ["cut: " + x for x in problems(cut)]
        if pr:
            excl.append({"case_draw": cd, "stage": stage, "reason": "; ".join(pr)})
            continue
        pending = any(r["stored_times"][o]["s"] is None for r in (bh, cut) for o in ("RD", "PC"))
        rows.append({"case_draw": cd, "stage": stage, "bh": bh, "cut": cut, "pending_in_stored": pending})
    queue = []
    for pend in (False, True):
        for r in rows:
            if r["pending_in_stored"] != pend:
                continue
            for loc in ("bh", "cut"):
                f = r[loc]
                tag = "aa-%s-%s" % (r["case_draw"], loc)
                wd = int(round(float(f["stored_watchdog_s"])))
                queue.append({"tag": tag, "case_draw": r["case_draw"], "loc": loc, "script": f["script"],
                              "script_sha256": f["script_sha256"], "limit": f["limit"], "watchdog": wd,
                              "watch": loc == "bh", "pending_in_stored": pend,
                              "est_s": (f["stored_elapsed_s"] if not pend else max(f["stored_elapsed_s"] or 0, f["limit"]))})
    doc = {"schema": "stage-aa-inventory-1", "area": AREA, "run_worktree": RUN_WT,
           "run_worktree_head": os.popen("git -C %s rev-parse HEAD" % RUN_WT).read().strip(),
           "run_worktree_clean": os.popen("git -C %s status --porcelain" % RUN_WT).read().strip() == "",
           "case_draws": rows, "exclusions": excl, "queue": queue,
           "worktrees": worktree_compare(wts),
           "est_total_jasper_s": round(sum(q["est_s"] or 0 for q in queue), 1)}
    with open(out, "x") as f:
        json.dump(doc, f, indent=1, sort_keys=True)
    print(json.dumps({"out": out, "case_draws": len(rows), "runs": len(queue), "exclusions": len(excl),
                      "est_total_jasper_s": doc["est_total_jasper_s"],
                      "worktrees_all_equal": {k: v["all_equal"] for k, v in doc["worktrees"].items()}}, indent=1))


def check(inv):
    doc = json.load(open(inv))
    bad = []
    for q in doc["queue"]:
        f = script_facts(q["script"])
        row = next(r for r in doc["case_draws"] if r["case_draw"] == q["case_draw"])[q["loc"]]
        for k in ("script_sha256", "load_tcl_sha256", "load_dir_tree_sha256"):
            if f.get(k) != row.get(k):
                bad.append({"tag": q["tag"], "field": k, "now": f.get(k), "inventory": row.get(k)})
    wt = worktree_compare(doc["worktrees"].keys())
    print(json.dumps({"ok": not bad and all(v["all_equal"] for v in wt.values()), "mismatches": bad,
                      "worktrees_all_equal": {k: v["all_equal"] for k, v in wt.items()},
                      "run_worktree_head": os.popen("git -C %s rev-parse HEAD" % RUN_WT).read().strip(),
                      "run_worktree_clean": os.popen("git -C %s status --porcelain" % RUN_WT).read().strip() == ""},
                     indent=1))


def last_json(p):
    try:
        lines = Path(p).read_text().strip().splitlines()
        return json.loads(lines[-1]) if lines else None
    except (OSError, ValueError):
        return None


def collect(inv):
    doc = json.load(open(inv))
    D = AREA + "/calls"
    out = []
    for q in doc["queue"]:
        t = q["tag"]
        row = next(r for r in doc["case_draws"] if r["case_draw"] == q["case_draw"])[q["loc"]]
        r = {"tag": t, "case_draw": q["case_draw"], "loc": q["loc"], "limit": q["limit"],
             "stored": row["stored_times"], "state": "queued", "repeat": None, "valid": None, "notes": []}
        if os.path.exists("%s/%s.call.started" % (D, t)):
            r["state"] = "running"
            r["started"] = Path("%s/%s.call.started" % (D, t)).read_text().strip()
        call = None
        if os.path.exists("%s/%s.call.json" % (D, t)):
            call = json.load(open("%s/%s.call.json" % (D, t)))
            r["state"] = "ended"
            r["call"] = {k: call.get(k) for k in ("host", "start_utc", "end_utc", "runner_rc", "load_start", "load_end",
                                                  "worktree_head", "worktree_clean")}
        res = last_json("%s/%s.runner.out" % (D, t))
        run_dir = res.get("run_dir") if isinstance(res, dict) else None
        if r["state"] == "ended":
            notes = r["notes"]
            if not res:
                notes.append("no runner result")
            else:
                r["runner_outcome"] = res.get("outcome")
                r["runner_elapsed_s"] = res.get("elapsed_seconds")
                if res.get("outcome") != "completed" or res.get("returncode") != 0:
                    notes.append("runner outcome %s rc %s" % (res.get("outcome"), res.get("returncode")))
            if run_dir:
                man = json.loads((Path(run_dir) / "manifest.json").read_text())
                r["run_dir"] = run_dir
                if man.get("script_sha256") != q["script_sha256"]:
                    notes.append("script sha256 differs from stored")
                if man.get("script") != q["script"]:
                    notes.append("script path differs")
                if man.get("engine_jobs") != 8:
                    notes.append("engine_jobs %s" % man.get("engine_jobs"))
                wrp = Path(run_dir) / "width-readback.txt"
                if wrp.is_file():
                    wr = wrp.read_text().split()
                    r["width_readback"] = " ".join(wr)
                    r["jobs_evidence"] = "width-readback.txt"
                    if "max_jobs=8" not in wr:
                        notes.append("width readback not 8")
                else:
                    # Amendment 2026-12-02: t2run.sh's CLI call does not opt in to width-readback.txt;
                    # accept Jasper's own console.log setting dump instead (proofgrid_max_jobs = 8 required).
                    try:
                        con = (Path(run_dir) / "console.log").read_text(errors="replace")
                    except OSError:
                        con = ""
                    vals = re.findall(r"^\s*proofgrid_max_jobs\s*=\s*(\S+)", con, re.M)
                    r["width_readback"] = "console.log proofgrid_max_jobs=%s" % ",".join(vals)
                    r["jobs_evidence"] = "console.log"
                    if not vals or any(v != "8" for v in vals):
                        notes.append("no width readback and console.log lacks proofgrid_max_jobs = 8")
                srcs = json.loads((Path(run_dir) / "sources.json").read_text())
                if any(k.endswith("/support/civ.tcl") and v != row["stored_civ_tcl_sha256"] for k, v in srcs.items()):
                    notes.append("civ.tcl sha256 differs from stored run's")
            if call and (call.get("worktree_clean") != "yes" or call.get("worktree_head") != doc["run_worktree_head"]):
                notes.append("run worktree head/clean differs from inventory")
            if q["loc"] == "cut" and run_dir:
                r["repeat"], r["repeat_meta"] = cut_times(run_dir)
            elif q["loc"] == "bh":
                wp = "%s/%s.watch.jsonl" % (D, t)
                if os.path.isfile(wp):
                    r["repeat"], r["repeat_meta"] = bh_times(wp)
                    if r["repeat_meta"].get("run_dir") != run_dir:
                        notes.append("watcher run_dir != runner run_dir")
                else:
                    notes.append("no watcher file")
            if r["repeat"] is None or (r.get("repeat_meta") or {}).get("error"):
                notes.append("no repeat time source")
            r["valid"] = not notes
        out.append(r)
    print(json.dumps({"inventory": inv, "rows": out}, indent=1, sort_keys=True))


if __name__ == "__main__":
    cmd = sys.argv[1]
    arg = dict(zip(sys.argv[2::2], sys.argv[3::2]))
    if cmd == "inventory":
        inventory(arg["--out"])
    elif cmd == "check":
        check(arg["--inv"])
    elif cmd == "collect":
        collect(arg["--inv"])
    else:
        sys.exit("unknown command")
