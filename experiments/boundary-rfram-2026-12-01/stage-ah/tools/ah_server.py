"""Stage AH server-side tool (Python 3.9, no third-party imports). No model call, no Jasper call.

Stage AH: the stored connected (BH, P1) final script of each helper set, unchanged except that contract laws are
ADDED as assumptions (nothing is cut):
  P4 = P1 + the `rf_ram` contract assumption lines of the same draw's stored M2-con cut final (P2 script);
  P5 = P1 + the ten reused `rf_ram_if` seed laws (BGE-case set, as rendered by Stage AD's ad_server.render_seeds).
The contract `assume` lines are copied byte for byte from their sources and inserted right after the last
`assume -name civ_gh_cert_*` line, before the `cti_rosters` emit (so Jasper's assume roster in that event lists
them). Nothing else changes: helpers, load line, engine settings, prove limit, targets, the no-cut check; the
time source stays the Stage T4 jg.log sidecar (t4watch.py), as for the P1 repeats of Stage AA.

Usage (on an EDA host, `python3 -I ah_server.py <cmd> ...`):
  plan                derive every P4/P5 script in memory, run all checks, print; writes nothing.
  build               as plan, then write $AH/sets/<id>/<pos>/{script.tcl,script.diff,plan.json} and
                      $AH/inventory.json (refuses existing files).
  check               re-derive every built script and require byte identity.
  collect             read $AH/calls/<tag>.* and print one JSON document (status, seconds, validity + reasons).
  test-build          write the negative-control script $AH/test/bogus-path/script.tcl (sw-2 P4 with one
                      contract path misspelled) and its plan.json; the TEST run must fail technically.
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
AH = A + "/stage-ah"
AA_INV = A + "/stage-aa/inventory.json"
AA_INV_SHA = "84636faa2f493b2e4a3f690bf176e00fc88613d5354ded8c33ae3686c22814b4"
T2RUN = A + "/stage-aa/tools/t2run.sh"
T2RUN_SHA = "ee8b22c251535eddb52c9f68ff37f5665eee5b7c9ddd02896018a961ee4acc56"
T4WATCH = A + "/stage-aa/tools/t4watch.py"
EXCLUDED = {"xori-1": "PC pending in all four Stage AA measurements (nothing proved anywhere)",
            "bge-1": "PC pending in all four Stage AA measurements (nothing proved anywhere)",
            "bge-2": "PC pending in all four Stage AA measurements (nothing proved anywhere)"}
ENV_ASSUMES = 5
PORTS = {"wrapper.uut.rf_ram": {"i_clk", "i_waddr", "i_wdata", "i_wen", "i_raddr", "i_ren", "o_rdata"},
         "wrapper.uut.rf_ram_if": None}   # rf_ram_if ports taken from Stage AD's seed template (civ_ports)

sys.path.insert(0, A + "/stage-aa/tools")
sys.path.insert(0, A + "/stage-ad/tools")
import aa_server  # noqa: E402  read-only helpers
import ad_server  # noqa: E402  read-only: render_seeds (checks the seed file sha256 and the stored seeded finals)


def shs(s):
    return hashlib.sha256(s.encode()).hexdigest()


def load_aa():
    got = aa_server.sha(AA_INV)
    if got != AA_INV_SHA:
        raise SystemExit("Stage AA inventory sha256 %s != %s" % (got, AA_INV_SHA))
    return json.load(open(AA_INV))


def p2_contract_lines(cut_script):
    t = Path(cut_script).read_text()
    return [l for l in t.splitlines(True) if re.match(r"^assume -name civ_hc_\S+ \{.*\}\n$", l)]


def p5_seed_lines():
    seed = ad_server.render_seeds("bge")
    lines = [l for l in seed["block"] if l.startswith("assume -name civ_hc_seed_")]
    if len(lines) != len(seed["names"]) or len(lines) != 10:
        raise ValueError("expected 10 rendered seed assume lines, got %d" % len(lines))
    ports = re.match(r"^set civ_ports \{(.*)\}\n$", seed["cuts"]["set civ_ports "]).group(1).split()
    return lines, seed, set(ports)


def path_check(lines, rfif_ports):
    """Every hierarchical name must be a port of rf_ram or rf_ram_if (resolves on the connected design)."""
    bad = []
    for l in lines:
        for m in re.finditer(r"wrapper\.uut\.(rf_ram(?:_if)?)\.([A-Za-z0-9_]+)", l):
            inst, port = "wrapper.uut." + m.group(1), m.group(2)
            allowed = PORTS[inst] if PORTS[inst] is not None else rfif_ports
            if port not in allowed:
                bad.append(m.group(0))
        rest = re.sub(r"wrapper\.uut\.rf_ram(?:_if)?\.[A-Za-z0-9_]+", "", l)
        if "wrapper." in rest:
            bad.append("other hierarchical name in: " + l.strip())
    return bad


def derive(row, pos, add_lines):
    """P1 script + add_lines after the last civ_gh_cert assume. Returns (plan, text, diff) or raises ValueError."""
    cd = row["case_draw"]
    bh = row["bh"]
    ref = bh["script"]
    if aa_server.sha(ref) != bh["script_sha256"]:
        raise ValueError("P1 script sha256 differs from Stage AA inventory")
    if aa_server.sha(bh["load_tcl"]) != bh["load_tcl_sha256"]:
        raise ValueError("P1 load.tcl sha256 differs from Stage AA inventory")
    lines = Path(ref).read_text().splitlines(True)
    gh = [i for i, l in enumerate(lines) if l.startswith("assume -name civ_gh_cert_")]
    if not gh or gh != list(range(gh[0], gh[-1] + 1)):
        raise ValueError("helper assume lines not found or not consecutive")
    at = gh[-1] + 1
    if not lines[at].startswith("civ::emit [dict create event cti_rosters "):
        raise ValueError("the line after the helpers is not the cti_rosters emit")
    if not add_lines:
        raise ValueError("NOT APPLICABLE: no contract line to add (the stored P2 final of this draw had no rf_ram "
                         "contract); the P4 script would equal P1 byte for byte")
    names = [re.match(r"^assume -name (\S+) ", l).group(1) for l in add_lines]
    existing = set(re.findall(r"^assume -name (\S+) ", "".join(lines), re.M))
    if existing & set(names) or len(set(names)) != len(names):
        raise ValueError("assume name clash")
    new_lines = lines[:at] + list(add_lines) + lines[at:]
    new = "".join(new_lines)
    diff = list(difflib.unified_diff(lines, new_lines, ref, "stage-ah/sets/%s/%s/script.tcl" % (cd, pos), n=0))
    minus = [l for l in diff if l.startswith("-") and not l.startswith("---")]
    plus = [l[1:] for l in diff if l.startswith("+") and not l.startswith("+++")]
    if minus or plus != list(add_lines):
        raise ValueError("diff is not exactly the added contract lines (removed %d, added %d)" % (len(minus), len(plus)))
    lim = re.findall(r"^set_prove_time_limit (\d+)s$", new, re.M)
    if lim != [str(bh["limit"])] or len(re.findall(r"^set civ_reason \[prove ", new, re.M)) != 1:
        raise ValueError("limit or prove call not as stored")
    if re.search(r"^\s*stopat ", new, re.M):
        raise ValueError("a stopat appears in the derived script")
    wd = next(q["watchdog"] for q in load_aa()["queue"] if q["tag"] == "aa-%s-bh" % cd)
    plan = {"schema": "stage-ah-script-1", "set_id": cd, "position": pos,
            "reference_script": ref, "reference_sha256": bh["script_sha256"],
            "load_tcl": bh["load_tcl"], "load_tcl_sha256": bh["load_tcl_sha256"],
            "helper_names": re.findall(r"^assume -name (civ_gh_\S+) ", new, re.M),
            "added_names": names, "added_lines": [l.rstrip("\n") for l in add_lines],
            "added_lines_sha256": shs("".join(add_lines)), "inserted_after_line": at,
            "limit_s": bh["limit"], "watchdog_s": wd, "engine_jobs": 8,
            "stored_civ_tcl_sha256": bh["stored_civ_tcl_sha256"],
            "diff_removed": 0, "diff_added": len(plus), "diff_check": "pass",
            "script_sha256": shs(new), "tool_sha256": aa_server.sha(__file__)}
    return plan, new, "".join(diff)


def all_derivations():
    inv = load_aa()
    seed_lines, seed, rfif_ports = p5_seed_lines()
    out, excl = [], []
    rows = [r for r in inv["case_draws"]]
    rows.sort(key=lambda r: bool(r["pending_in_stored"]))     # Stage AA queue order
    for r in rows:
        cd = r["case_draw"]
        if cd in EXCLUDED:
            excl.append({"set_id": cd, "position": "P4,P5", "reason": "excluded in advance: " + EXCLUDED[cd]})
            continue
        if aa_server.sha(r["cut"]["script"]) != r["cut"]["script_sha256"]:
            raise SystemExit("P2 script sha256 differs from Stage AA inventory for %s" % cd)
        p4 = p2_contract_lines(r["cut"]["script"])
        # the Stage AD derived script of this set must carry exactly these seed lines (cross-check)
        adp = [p for p in (Path(A, "stage-ad/sets", cd, "script.tcl"), Path(A, "stage-ad/sets-internal", cd,
                                                                                  "script.tcl")) if p.is_file()]
        if len(adp) != 1:
            raise SystemExit("no unique Stage AD script for %s" % cd)
        ad_lines = [l for l in adp[0].read_text().splitlines(True) if l.startswith("assume -name civ_hc_seed_")]
        if ad_lines != seed_lines:
            raise SystemExit("Stage AD script of %s does not carry the rendered seed lines" % cd)
        for pos, add in (("p4", p4), ("p5", seed_lines)):
            bad = path_check(add, rfif_ports)
            if bad:
                excl.append({"set_id": cd, "position": pos, "reason": "path check failed: %s" % bad})
                continue
            try:
                plan, text, diff = derive(r, pos, add)
            except ValueError as e:
                excl.append({"set_id": cd, "position": pos, "reason": str(e)})
                continue
            plan["contract_source"] = (r["cut"]["script"] if pos == "p4" else seed["seed_file"])
            plan["contract_source_sha256"] = (r["cut"]["script_sha256"] if pos == "p4" else seed["seed_file_sha256"])
            plan["stage_ad_script_crosscheck"] = str(adp[0])
            out.append((plan, text, diff))
    return inv, out, excl


def run(write):
    inv, out, excl = all_derivations()
    rows = []
    for plan, text, diff in out:
        d = Path(AH, "sets", plan["set_id"], plan["position"])
        state = "derived"
        if write:
            d.mkdir(parents=True, exist_ok=False)
            (d / "script.tcl").write_text(text)
            (d / "script.diff").write_text(diff)
            plan["script"] = str(d / "script.tcl")
            plan["tag"] = "ah-%s-%s" % (plan["set_id"], plan["position"])
            (d / "plan.json").write_text(json.dumps(plan, indent=1, sort_keys=True) + "\n")
            state = "written"
        rows.append({"set_id": plan["set_id"], "pos": plan["position"], "state": state, "limit_s": plan["limit_s"],
                     "added": plan["added_names"], "diff": "-0 +%d %s" % (plan["diff_added"], plan["diff_check"]),
                     "script_sha256": plan["script_sha256"][:16]})
    if write:
        ip = Path(AH, "inventory.json")
        if ip.exists():
            raise SystemExit("inventory.json exists; refusing")
        order = [("p4", r["set_id"]) for r in rows if r["pos"] == "p4"]
        queue = []
        for r in rows:
            queue.append({"tag": "ah-%s-%s" % (r["set_id"], r["pos"]), "set_id": r["set_id"], "pos": r["pos"]})
        ip.write_text(json.dumps({"schema": "stage-ah-inventory-1", "aa_inventory": AA_INV,
                                  "aa_inventory_sha256": AA_INV_SHA, "queue": queue, "excluded": excl,
                                  "run_worktree_head": inv["run_worktree_head"], "t2run_sha256": T2RUN_SHA,
                                  "t4watch_sha256": aa_server.sha(T4WATCH), "tool_sha256": aa_server.sha(__file__)},
                                 indent=1, sort_keys=True) + "\n")
    print(json.dumps({"scripts": rows, "excluded": excl, "n_scripts": len(rows)}, indent=1))


def check():
    inv, out, excl = all_derivations()
    bad, ok = [], []
    for plan, text, diff in out:
        d = Path(AH, "sets", plan["set_id"], plan["position"])
        probs = []
        if (d / "script.tcl").read_text() != text:
            probs.append("script.tcl differs")
        if (d / "script.diff").read_text() != diff:
            probs.append("script.diff differs")
        p = json.load(open(d / "plan.json"))
        for k in ("script_sha256", "reference_sha256", "added_lines_sha256", "limit_s", "watchdog_s"):
            if p[k] != plan[k]:
                probs.append("plan field %s differs" % k)
        (bad if probs else ok).append({"tag": p["tag"], "problems": probs} if probs else p["tag"])
    print(json.dumps({"ok": not bad, "checked": ok, "problems": bad,
                      "t2run_sha256_ok": aa_server.sha(T2RUN) == T2RUN_SHA}, indent=1))


def test_build():
    inv = load_aa()
    r = next(x for x in inv["case_draws"] if x["case_draw"] == "sw-2")
    add = p2_contract_lines(r["cut"]["script"])
    bogus = [add[0].replace("wrapper.uut.rf_ram.i_raddr", "wrapper.uut.rf_ram.i_raddr_BOGUS", 1)]
    plan, text, diff = derive(r, "test-bogus", bogus)
    d = Path(AH, "test", "bogus-path")
    d.mkdir(parents=True, exist_ok=False)
    (d / "script.tcl").write_text(text)
    (d / "script.diff").write_text(diff)
    plan["script"] = str(d / "script.tcl")
    plan["tag"] = "ahtest-bogus-path"
    plan["note"] = "TEST, not data: negative control; one contract path misspelled; the run must not complete"
    (d / "plan.json").write_text(json.dumps(plan, indent=1, sort_keys=True) + "\n")
    print(json.dumps({"written": str(d), "added": plan["added_lines"]}, indent=1))


def one_call(tag, plan, head):
    D = AH + "/calls"
    r = {"tag": tag, "set_id": plan["set_id"], "pos": plan["position"], "limit_s": plan["limit_s"],
         "state": "queued", "valid": None, "notes": [], "times": None}
    if not os.path.exists("%s/%s.call.started" % (D, tag)):
        return r
    r["state"] = "running"
    r["started"] = Path("%s/%s.call.started" % (D, tag)).read_text().strip()
    try:
        r["launch_line"] = Path("%s/%s.launch.txt" % (D, tag)).read_text().strip()
    except OSError:
        pass
    cj = "%s/%s.call.json" % (D, tag)
    if not os.path.exists(cj):
        return r
    call = json.load(open(cj))
    r["state"] = "ended"
    r["call"] = {k: call.get(k) for k in ("host", "start_utc", "end_utc", "runner_rc", "load_start", "load_end",
                                          "worktree_head", "worktree_clean")}
    n = r["notes"]
    res = aa_server.last_json("%s/%s.runner.out" % (D, tag))
    run_dir = res.get("run_dir") if isinstance(res, dict) else None
    if not res:
        n.append("no runner result")
    else:
        r["runner_outcome"] = res.get("outcome")
        if res.get("outcome") != "completed" or res.get("returncode") != 0:
            n.append("runner outcome %s rc %s" % (res.get("outcome"), res.get("returncode")))
    if call.get("runner_rc") != 0:
        n.append("runner_rc %s" % call.get("runner_rc"))
    if call.get("worktree_clean") != "yes" or call.get("worktree_head") != head:
        n.append("run worktree head/clean differs (%s, %s)" % (call.get("worktree_head"), call.get("worktree_clean")))
    if run_dir:
        r["run_dir"] = run_dir
        man = json.loads((Path(run_dir) / "manifest.json").read_text())
        if man.get("script") != plan["script"]:
            n.append("manifest script path differs")
        if man.get("script_sha256") != plan["script_sha256"]:
            n.append("manifest script sha256 differs from plan")
        if man.get("engine_jobs") != 8:
            n.append("engine_jobs %s" % man.get("engine_jobs"))
        try:
            con = (Path(run_dir) / "console.log").read_text(errors="replace")
        except OSError:
            con = ""
        vals = re.findall(r"^\s*proofgrid_max_jobs\s*=\s*(\S+)", con, re.M)
        r["jobs_evidence"] = "console.log proofgrid_max_jobs=%s" % ",".join(vals)
        if not vals or any(v != "8" for v in vals):
            n.append("console.log lacks proofgrid_max_jobs = 8")
        # any console warning/error line that names an added assumption
        warn = [l.strip() for l in con.splitlines() if re.search(r"(WARNING|ERROR)", l)
                and any(x in l for x in plan["added_names"])]
        r["console_lines_naming_added"] = warn[:5]
        if warn:
            n.append("console warning/error names an added assumption")
        srcs = json.loads((Path(run_dir) / "sources.json").read_text())
        civ = [v for k, v in srcs.items() if k.endswith("/support/civ.tcl")]
        if civ != [plan["stored_civ_tcl_sha256"]]:
            n.append("civ.tcl sha256 differs from the stored P1 run's")
        ev = aa_server.jl(Path(run_dir) / "events.jsonl")
        ro = [e for e in ev if e.get("event") == "cti_rosters"]
        names = [a.split("::")[-1] for a in (ro[-1]["assumes"].split() if ro else [])]
        civn = sorted(x for x in names if x.startswith("civ_"))
        r["assume_roster_civ"] = civn
        if civn != sorted(plan["helper_names"] + plan["added_names"]) or len(names) - len(civn) != ENV_ASSUMES:
            n.append("Jasper assume roster differs from helpers + added contracts + 5 environment assumptions")
        if any(e.get("event") == "h_cut" for e in ev):
            n.append("a cut event appears")
        pol = [e for e in ev if e.get("event") == "proof_policy"]
        if not pol or pol[0].get("prove_time_limit") != "%ds" % plan["limit_s"]:
            n.append("proof_policy limit differs")
        wp = "%s/%s.watch.jsonl" % (D, tag)
        if os.path.isfile(wp):
            r["times"], r["time_meta"] = aa_server.bh_times(wp)
            if r["time_meta"].get("error"):
                n.append(r["time_meta"]["error"])
            if r["time_meta"].get("run_dir") != run_dir:
                n.append("watcher run_dir != runner run_dir")
        else:
            n.append("no watcher file")
        # runner's own verdicts (property events) as a cross-check of status
        r["runner_status"] = {aa_server.SHORT[p]: e.get("status") for e in ev if e.get("event") == "property"
                              for p in aa_server.PROPS if p in str(e.get("property", ""))}
    else:
        n.append("no run_dir")
    r["valid"] = not n
    return r


CONTROL = ["andi-1", "andi-2", "xori-4", "slt-2"]


def control_build():
    """Load control (added 2026-12-03): rerun the stored P1 script unchanged, once, for CONTROL sets.
    Writes $AH/control/<id>/plan.json and $AH/inventory-control.json (refuses existing files)."""
    inv = load_aa()
    ip = Path(AH, "inventory-control.json")
    if ip.exists():
        raise SystemExit("inventory-control.json exists; refusing")
    queue = []
    for cd in CONTROL:
        r = next(x for x in inv["case_draws"] if x["case_draw"] == cd)
        bh = r["bh"]
        if aa_server.sha(bh["script"]) != bh["script_sha256"]:
            raise SystemExit("P1 script sha256 differs from Stage AA inventory for %s" % cd)
        text = Path(bh["script"]).read_text()
        wd = next(q["watchdog"] for q in inv["queue"] if q["tag"] == "aa-%s-bh" % cd)
        plan = {"schema": "stage-ah-control-1", "set_id": cd, "position": "p1ctl", "script": bh["script"],
                "script_sha256": bh["script_sha256"], "reference_script": bh["script"],
                "helper_names": re.findall(r"^assume -name (civ_gh_\S+) ", text, re.M), "added_names": [],
                "limit_s": bh["limit"], "watchdog_s": wd, "engine_jobs": 8,
                "stored_civ_tcl_sha256": bh["stored_civ_tcl_sha256"], "tag": "ahc-%s-p1" % cd,
                "note": "load control: stored P1 script run unchanged at its stored path",
                "tool_sha256": aa_server.sha(__file__)}
        d = Path(AH, "control", cd)
        d.mkdir(parents=True, exist_ok=False)
        (d / "plan.json").write_text(json.dumps(plan, indent=1, sort_keys=True) + "\n")
        queue.append({"tag": plan["tag"], "set_id": cd, "pos": "p1ctl"})
    ip.write_text(json.dumps({"schema": "stage-ah-control-inventory-1", "queue": queue, "excluded": [],
                              "run_worktree_head": inv["run_worktree_head"]}, indent=1, sort_keys=True) + "\n")
    print(json.dumps(queue, indent=1))


def collect_control():
    inv = json.load(open(AH + "/inventory-control.json"))
    out = [one_call(q["tag"], json.load(open(Path(AH, "control", q["set_id"], "plan.json"))), inv["run_worktree_head"])
           for q in inv["queue"]]
    print(json.dumps({"inventory": AH + "/inventory-control.json", "excluded": [], "calls": out,
                      "test_negative_control": None}, indent=1, sort_keys=True))


def collect():
    inv = json.load(open(AH + "/inventory.json"))
    out = []
    for q in inv["queue"]:
        plan = json.load(open(Path(AH, "sets", q["set_id"], q["pos"], "plan.json")))
        out.append(one_call(q["tag"], plan, inv["run_worktree_head"]))
    tp = Path(AH, "test", "bogus-path", "plan.json")
    test = None
    if tp.is_file():
        test = one_call("ahtest-bogus-path", json.load(open(tp)), inv["run_worktree_head"])
        try:
            test["runner_err_tail"] = Path(AH, "calls", "ahtest-bogus-path.runner.err").read_text()[-600:]
        except OSError:
            pass
    print(json.dumps({"inventory": AH + "/inventory.json", "excluded": inv["excluded"], "calls": out,
                      "test_negative_control": test}, indent=1, sort_keys=True))


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "plan":
        run(False)
    elif cmd == "build":
        run(True)
    elif cmd == "check":
        check()
    elif cmd == "collect":
        collect()
    elif cmd == "control-build":
        control_build()
    elif cmd == "collect-control":
        collect_control()
    elif cmd == "test-build":
        test_build()
    else:
        sys.exit("unknown command")
