"""Stage AL server-side tool (Python 3.9, no third-party imports). No model call, no Jasper call.

Helper ablation on the stored Stage AG bge-7 round-3 retry script (stage-al/PROTOCOL.md). Each run's script is the
stored script with (a) the assume lines of the left-out helpers removed and (b) `set_prove_time_limit 60s` changed to
300s; the zero-context diff must show exactly that.

  python3 -I al_server.py plan      derive all ten scripts in memory, check, print; writes nothing
  python3 -I al_server.py build     as plan, then write $AL/runs/<id>/{script.tcl,script.diff,plan.json} (refuses existing)
  python3 -I al_server.py check     re-derive and require byte identity with the built files
  python3 -I al_server.py collect   one JSON document: per run state, validity reasons, RD/PC status and seconds
"""
import difflib, hashlib, json, os, re, sys
from pathlib import Path

try:
    FP = os.environ.get("CIV_SITE_ROOT") or open(os.path.expanduser("~/.civ_site_root")).read().strip()
except OSError:
    FP = ""
if not FP.startswith("/"):
    raise SystemExit("set CIV_SITE_ROOT (or ~/.civ_site_root) to the absolute project root on the hosts")
A = FP + "/artifacts/boundary-rfram-20261201"
AL = A + "/stage-al"
SRC = A + "/stage-ag/global/bge-7/ag-g-bge-7/batch3/retry/script.tcl"
SRC_SHA = "002452bddc0690228028a94f0319dd4c6790d5d8afde1e5ce962e0f155518a2e"
STORED_RUN = FP + "/artifacts/runs/20261203T105203Z-serv_hierarchy-serv_insn_bge-global_retry-c0411459c1ab"
CIV_TCL_SHA = "8773f23a1f72cdcd57c36f0273b7a58ba02edd155f6add4b8d781092f13ae59d"
HEAD = "bd91ea3f5e1bf25a84f1f51ebffb3dd3a3a3230c"
LIMIT, WATCHDOG, JOBS, ENV_ASSUMES = 300, 420, 8, 5
HELPERS = {1: "h_retire_frame", 2: "h_counter_fetch_idle", 3: "h_decode_tracks_rvfi_insn",
           4: "h_pc_shift_alignment", 5: "h_pc_aligned", 6: "h_pc_aligned_shift"}
RUNS = dict([("A0", [1, 2, 3, 4, 5, 6])] +
            [("A%d" % k, [j for j in range(1, 7) if j != k]) for k in range(1, 7)] +
            [("A7", [5, 6]), ("A8", [5]), ("A9", [1, 2, 3, 4])])
ORDER = ["A0", "A1", "A2", "A3", "A4", "A5", "A6", "A7", "A8", "A9"]
PROPS = {"o_rd_wdata_match": "RD", "o_pc_wdata_match": "PC"}
V = re.compile(r'INFO \(IPF05\d\): \d+\.\d+\.(\w+): The property "[^"]*\.(o_rd_wdata_match|o_pc_wdata_match)" '
               r'was (proven|covered|violated|unreachable)[^0-9]*([0-9.]+) s')


def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def shs(s):
    return hashlib.sha256(s.encode()).hexdigest()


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


def derive(rid, keep):
    if sha(SRC) != SRC_SHA:
        raise SystemExit("stored retry script sha256 differs")
    lines = Path(SRC).read_text().splitlines(True)
    cert = {int(m.group(1)): i for i, l in enumerate(lines) for m in [re.match(r"^assume -name civ_gh_cert_(\d+) ", l)] if m}
    if sorted(cert) != list(range(1, 7)):
        raise SystemExit("stored script does not carry civ_gh_cert_1..6")
    lim = [i for i, l in enumerate(lines) if l == "set_prove_time_limit 60s\n"]
    if len(lim) != 1:
        raise SystemExit("stored limit line not found once")
    drop = {cert[k] for k in cert if k not in keep}
    new_lines = [("set_prove_time_limit %ds\n" % LIMIT if i == lim[0] else l) for i, l in enumerate(lines) if i not in drop]
    new = "".join(new_lines)
    diff = list(difflib.unified_diff(lines, new_lines, SRC, "stage-al/runs/%s/script.tcl" % rid, n=0))
    minus = [l[1:] for l in diff if l.startswith("-") and not l.startswith("---")]
    plus = [l[1:] for l in diff if l.startswith("+") and not l.startswith("+++")]
    want_minus = sorted([lines[i] for i in drop] + ["set_prove_time_limit 60s\n"])
    if sorted(minus) != want_minus or plus != ["set_prove_time_limit %ds\n" % LIMIT]:
        raise SystemExit("%s: diff is not exactly the removed helpers and the limit line" % rid)
    if re.search(r"^\s*stopat ", new, re.M) or len(re.findall(r"^set civ_reason \[prove ", new, re.M)) != 1:
        raise SystemExit("%s: stopat or prove call not as stored" % rid)
    names = re.findall(r"^assume -name (civ_gh_cert_\d+) ", new, re.M)
    if names != ["civ_gh_cert_%d" % k for k in keep]:
        raise SystemExit("%s: kept assume names differ" % rid)
    plan = {"schema": "stage-al-run-1", "id": rid, "tag": "al-bge7-%s" % rid, "keep": keep,
            "kept_helpers": [HELPERS[k] for k in keep], "kept_names": names,
            "left_out": [HELPERS[k] for k in HELPERS if k not in keep],
            "reference_script": SRC, "reference_sha256": SRC_SHA, "stored_run": STORED_RUN,
            "limit_s": LIMIT, "watchdog_s": WATCHDOG, "engine_jobs": JOBS, "civ_tcl_sha256": CIV_TCL_SHA,
            "worktree": FP + "/worktrees/rfram-stageag-bd91ea3", "worktree_head": HEAD,
            "diff_removed_assumes": len(drop), "diff_check": "pass", "script_sha256": shs(new),
            "tool_sha256": sha(__file__)}
    return plan, new, "".join(diff)


def build(write):
    rows = []
    for rid in ORDER:
        plan, text, diff = derive(rid, RUNS[rid])
        if write:
            d = Path(AL, "runs", rid)
            d.mkdir(parents=True, exist_ok=False)
            (d / "script.tcl").write_text(text)
            (d / "script.diff").write_text(diff)
            plan["script"] = str(d / "script.tcl")
            (d / "plan.json").write_text(json.dumps(plan, indent=1, sort_keys=True) + "\n")
        rows.append({"id": rid, "keep": plan["kept_names"], "removed": plan["diff_removed_assumes"],
                     "script_sha256": plan["script_sha256"][:16]})
    print(json.dumps({"runs": rows, "written": write}, indent=1))


def check():
    bad = []
    for rid in ORDER:
        plan, text, diff = derive(rid, RUNS[rid])
        d = Path(AL, "runs", rid)
        p = json.load(open(d / "plan.json"))
        if (d / "script.tcl").read_text() != text or (d / "script.diff").read_text() != diff \
                or p["script_sha256"] != plan["script_sha256"]:
            bad.append(rid)
    print(json.dumps({"ok": not bad, "problems": bad}, indent=1))


def times(wp):
    rows = jl(wp)
    res = {k: {"s": None, "status": "pending"} for k in ("RD", "PC")}
    t36 = next((r["t"] for r in rows if r.get("event") == "log" and "IPF036" in r.get("line", "")), None)
    run = next((r.get("run_dir") for r in rows if r.get("event") == "run_dir"), None)
    if t36 is None:
        return res, {"error": "no IPF036 line", "run_dir": run}
    for r in rows:
        m = r.get("event") == "log" and V.search(r.get("line", ""))
        if m and res[PROPS[m.group(2)]]["s"] is None:
            res[PROPS[m.group(2)]] = {"s": round(r["t"] - t36, 2), "status": m.group(3), "engine": m.group(1),
                                      "engine_local": float(m.group(4))}
    return res, {"run_dir": run, "ipf036_t": t36}


def one(rid):
    plan = json.load(open(Path(AL, "runs", rid, "plan.json")))
    D, tag = AL + "/calls", plan["tag"]
    r = {"id": rid, "tag": tag, "kept": plan["kept_helpers"], "left_out": plan["left_out"], "state": "queued",
         "valid": None, "notes": [], "times": None}
    if not os.path.exists("%s/%s.call.started" % (D, tag)):
        return r
    r["state"] = "running"
    r["started"] = Path("%s/%s.call.started" % (D, tag)).read_text().strip()
    cj = "%s/%s.call.json" % (D, tag)
    if not os.path.exists(cj):
        return r
    call = json.load(open(cj))
    r["state"] = "ended"
    r["call"] = {k: call.get(k) for k in ("host", "start_utc", "end_utc", "runner_rc", "load_start", "load_end",
                                          "gate_start", "worktree_head", "worktree_clean")}
    n = r["notes"]
    try:
        res = json.loads(Path("%s/%s.runner.out" % (D, tag)).read_text().strip().splitlines()[-1])
    except (OSError, ValueError, IndexError):
        res = None
    if not res:
        n.append("no runner result")
        return dict(r, valid=False)
    r["runner_outcome"] = res.get("outcome")
    if res.get("outcome") != "completed" or res.get("returncode") != 0 or call.get("runner_rc") != 0:
        n.append("runner outcome %s rc %s" % (res.get("outcome"), res.get("returncode")))
    if call.get("worktree_head") != HEAD or call.get("worktree_clean") != "yes":
        n.append("worktree head/clean differs")
    run_dir = res.get("run_dir")
    if not run_dir:
        n.append("no run_dir")
        return dict(r, valid=False)
    r["run_dir"] = run_dir
    man = json.loads((Path(run_dir) / "manifest.json").read_text())
    if man.get("script_sha256") != plan["script_sha256"] or man.get("script") != plan["script"]:
        n.append("manifest script differs from plan")
    if man.get("engine_jobs") != JOBS:
        n.append("engine_jobs %s" % man.get("engine_jobs"))
    con = (Path(run_dir) / "console.log").read_text(errors="replace") if (Path(run_dir) / "console.log").is_file() else ""
    vals = re.findall(r"^\s*proofgrid_max_jobs\s*=\s*(\S+)", con, re.M)
    if not vals or any(v != str(JOBS) for v in vals):
        n.append("console proofgrid_max_jobs %s" % vals)
    srcs = json.loads((Path(run_dir) / "sources.json").read_text())
    if [v for k, v in srcs.items() if k.endswith("/support/civ.tcl")] != [CIV_TCL_SHA]:
        n.append("civ.tcl sha256 differs")
    ev = jl(Path(run_dir) / "events.jsonl")
    ro = [e for e in ev if e.get("event") == "cti_rosters"]
    names = [a.split("::")[-1] for a in (ro[-1]["assumes"].split() if ro else [])]
    civ = sorted(x for x in names if x.startswith("civ_"))
    r["assume_roster_civ"] = civ
    if civ != sorted(plan["kept_names"]) or len(names) - len(civ) != ENV_ASSUMES:
        n.append("assume roster differs from kept helpers + 5 environment assumptions")
    pol = [e for e in ev if e.get("event") == "proof_policy"]
    if not pol or pol[0].get("prove_time_limit") != "%ds" % LIMIT:
        n.append("proof_policy limit differs")
    if any(e.get("event") in ("h_cut",) for e in ev):
        n.append("cut event")
    r["runner_status"] = {PROPS[p]: e.get("status") for e in ev if e.get("event") == "property"
                          for p in PROPS if p in str(e.get("property", ""))}
    r["jasper_time"] = {PROPS[p]: e.get("time") for e in ev if e.get("event") == "property"
                        for p in PROPS if p in str(e.get("property", ""))}
    wp = "%s/%s.watch.jsonl" % (D, tag)
    if os.path.isfile(wp):
        r["times"], r["time_meta"] = times(wp)
        if r["time_meta"].get("error"):
            n.append(r["time_meta"]["error"])
        elif r["time_meta"].get("run_dir") != run_dir:
            n.append("watcher run_dir != runner run_dir")
    else:
        n.append("no watcher file")
    r["valid"] = not n
    return r


def collect():
    print(json.dumps({"stage": "AL", "base": SRC, "calls": [one(rid) for rid in ORDER]}, indent=1, sort_keys=True))


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "plan":
        build(False)
    elif cmd == "build":
        build(True)
    elif cmd == "check":
        check()
    elif cmd == "collect":
        collect()
    else:
        sys.exit(__doc__)
