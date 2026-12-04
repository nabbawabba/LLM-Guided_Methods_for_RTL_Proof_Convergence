"""Stage AM server-side tool (Python 3.9, no third-party imports). No model call, no Jasper call.

BGE helper transfer (stage-am/PROTOCOL.md). Scripts are derived lazily: a run's script is written only when the runs
it depends on have ended, because its assumptions depend on their outcome.

  python3 -I am_server.py ready     write the scripts of every run that is now ready and not yet built; print the
                                    ready-and-not-launched run ids in launch priority order (JSON)
  python3 -I am_server.py plan      dry: print what `ready` would build now; writes nothing
  python3 -I am_server.py collect   one JSON document: every run, its state, validity reasons and outcome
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
AM = A + "/stage-am"
BGE7 = A + "/stage-ag/global/bge-7/ag-g-bge-7"
T_PROOF = BGE7 + "/batch3/h-proof-h_pc_aligned/script.tcl"
T_PROOF_SHA = "bf463dad2b66de61a2e2e68689394ed74c35dd396e944428bd45e5edb3491477"
T_FINAL = BGE7 + "/batch3/retry/script.tcl"
T_FINAL_SHA = "002452bddc0690228028a94f0319dd4c6790d5d8afde1e5ce962e0f155518a2e"
H_SRC = BGE7 + "/final-shared/solve/script.tcl"
CIV_TCL_SHA = "8773f23a1f72cdcd57c36f0273b7a58ba02edd155f6add4b8d781092f13ae59d"
HEAD = "bd91ea3f5e1bf25a84f1f51ebffb3dd3a3a3230c"
WT = FP + "/worktrees/rfram-stageag-bd91ea3"
CASES = ["add", "xori", "srai", "jalr", "sw", "andi", "sb", "slt"]
HELPERS = {1: "h_retire_frame", 2: "h_counter_fetch_idle", 3: "h_decode_tracks_rvfi_insn",
           4: "h_pc_shift_alignment", 5: "h_pc_aligned", 6: "h_pc_aligned_shift"}
ROUND = {1: 1, 2: 1, 3: 2, 4: 2, 5: 3, 6: 3}
SETS = {"S2": [2, 5], "S6": [1, 2, 3, 4, 5, 6]}
AK = {6: A + "/stage-ak/global/jalr-6/ak-g-jalr-6", 7: A + "/stage-ak/global/jalr-7/ak-g-jalr-7"}
X7 = "civ_gh_x7_pc_aligned"
ENV_ASSUMES = 5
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
    try:
        with open(p, errors="replace") as f:
            for line in f:
                try:
                    out.append(json.loads(line))
                except ValueError:
                    pass
    except OSError:
        pass
    return out


def load_of(case):
    return A + "/stage-ae/global/%s-5/ae-g-%s-5/job/prepared/load.tcl" % (case, case)


def helper_lines():
    lines = [l for l in Path(H_SRC).read_text().splitlines(True) if l.startswith("assume -name civ_gh_cert_")]
    if [int(re.match(r"assume -name civ_gh_cert_(\d+) ", l).group(1)) for l in lines] != [1, 2, 3, 4, 5, 6]:
        raise SystemExit("bge-7 final does not carry civ_gh_cert_1..6")
    return {k: lines[k - 1] for k in range(1, 7)}


def expr(line):
    return re.match(r"^assume -name \S+ (\{.*\})\n$", line).group(1)


def swap_load(lines, case):
    if not lines[0].startswith('source "') or not lines[0].rstrip().endswith('/job/prepared/load.tcl"'):
        raise SystemExit("template line 1 is not the load line")
    return ['source "%s"\n' % load_of(case)] + lines[1:]


# ---- derivations ------------------------------------------------------------------------------------------------

def derive_proof(case, k, assumed):
    if sha(T_PROOF) != T_PROOF_SHA:
        raise SystemExit("proof template sha differs")
    H = helper_lines()
    t = swap_load(Path(T_PROOF).read_text().splitlines(True), case)
    ai = [i for i, l in enumerate(t) if l.startswith("assert -name civ_gh_1 ")]
    if len(ai) != 1 or t[ai[0] + 1].startswith("civ::emit [dict create event cti_rosters") is False:
        raise SystemExit("proof template assert line not found")
    new = t[:ai[0]] + [H[j] for j in assumed] + ["assert -name civ_gh_1 %s\n" % expr(H[k])] + t[ai[0] + 1:]
    text = "".join(new)
    if re.search(r"^\s*stopat ", text, re.M) or "set_prove_time_limit 60s\n" not in text:
        raise SystemExit("proof script check failed")
    return text, {"kind": "recert", "case": case, "helper": HELPERS[k], "k": k, "round": ROUND[k],
                  "assumed_names": ["civ_gh_cert_%d" % j for j in assumed],
                  "assumed_helpers": [HELPERS[j] for j in assumed], "limit_s": 60, "watchdog_s": 150,
                  "template": T_PROOF, "template_sha256": T_PROOF_SHA}


def derive_final(case, add, names, ids, extra):
    if sha(T_FINAL) != T_FINAL_SHA:
        raise SystemExit("final template sha differs")
    t = swap_load(Path(T_FINAL).read_text().splitlines(True), case)
    gh = [i for i, l in enumerate(t) if l.startswith("assume -name civ_gh_cert_")]
    if len(gh) != 6 or gh != list(range(gh[0], gh[0] + 6)):
        raise SystemExit("final template helper block not found")
    new = t[:gh[0]] + list(add) + t[gh[-1] + 1:]
    if new.count("set_prove_time_limit 60s\n") != 1:
        raise SystemExit("final template limit line")
    new = [("set_prove_time_limit 900s\n" if l == "set_prove_time_limit 60s\n" else l) for l in new]
    text = "".join(new)
    if re.search(r"^\s*stopat ", text, re.M) or len(re.findall(r"^set civ_reason \[prove ", text, re.M)) != 1:
        raise SystemExit("final script check failed")
    got = re.findall(r"^assume -name (civ_gh_\S+) ", text, re.M)
    if got != names:
        raise SystemExit("final assume names differ")
    plan = {"kind": "final", "case": case, "assumed_names": names, "assumed_helpers": ids, "limit_s": 900,
            "watchdog_s": 1020, "template": T_FINAL, "template_sha256": T_FINAL_SHA}
    plan.update(extra)
    return text, plan


# ---- state -------------------------------------------------------------------------------------------------------

def tag(rid):
    return "am-" + rid


def run_state(rid):
    D = AM + "/calls/" + tag(rid)
    if os.path.exists(D + ".call.json"):
        return "ended"
    if os.path.exists(D + ".call.started"):
        return "running"
    if os.path.exists(AM + "/runs/%s/plan.json" % rid):
        return "built"
    return "none"


def recert_result(rid):
    """'proven' / 'cex' / 'undetermined' / 'invalid' for an ended re-certification run, else None."""
    if run_state(rid) != "ended":
        return None
    r = one(rid)
    if not r["valid"]:
        return "invalid"
    return (r.get("helper_status") or {}).get("status") or "invalid"


def certified(case):
    """{k: status} for the case's ended re-certification runs."""
    return {k: recert_result("R-%s-c%d" % (case, k)) for k in range(1, 7)}


def schedule():
    """[(rid, text, plan)] of every run whose inputs are complete, in priority order (recert, finals, jalr)."""
    out = []
    H = helper_lines()
    for case in CASES:
        st = certified(case)
        for k in range(1, 7):
            earlier = [j for j in range(1, 7) if ROUND[j] < ROUND[k]]
            if all(st[j] is not None for j in earlier):
                assumed = [j for j in earlier if st[j] == "proven"]
                text, plan = derive_proof(case, k, assumed)
                out.append(("R-%s-c%d" % (case, k), text, plan))
    for case in CASES:
        st = certified(case)
        if any(v is None for v in st.values()):
            continue
        ok = {k for k, v in st.items() if v == "proven"}
        sets = {s: [k for k in ks if k in ok] for s, ks in SETS.items()}
        for s in ("S6", "S2"):
            ks = sets[s]
            if not ks or (s == "S2" and ks == sets["S6"]):
                continue
            text, plan = derive_final(case, [H[k] for k in ks], ["civ_gh_cert_%d" % k for k in ks],
                                      [HELPERS[k] for k in ks], {"set": s, "set_members": SETS[s]})
            out.append(("F-%s-%s" % (case, s), text, plan))
    if certified("jalr")[5] == "proven":
        for d, cell in AK.items():
            src = cell + "/final-shared/solve/script.tcl"
            own = [l for l in Path(src).read_text().splitlines(True) if l.startswith("assume -name civ_gh_cert_")]
            req = json.load(open(cell + "/final-shared/request.json"))
            ids = [c.get("candidate_id") or (c.get("binding") or {}).get("candidate_id") for c in req["certificates"]]
            if len(own) != 7 or len(ids) != 7:
                raise SystemExit("AK jalr-%d final does not carry 7 helpers" % d)
            add = own + [H[5].replace("assume -name civ_gh_cert_5 ", "assume -name %s " % X7, 1)]
            names = [re.match(r"^assume -name (\S+) ", l).group(1) for l in add]
            text, plan = derive_final("jalr", add, names, ids + ["h_pc_aligned (bge-7, re-certified on jalr)"],
                                      {"set": "AK-jalr-%d+h_pc_aligned" % d, "helper_source_script": src,
                                       "helper_source_sha256": sha(src)})
            out.append(("J-%d" % d, text, plan))
    return out


def build_ready(write):
    ready = []
    for rid, text, plan in schedule():
        st = run_state(rid)
        d = Path(AM, "runs", rid)
        if st == "none":
            if write:
                d.mkdir(parents=True, exist_ok=False)
                (d / "script.tcl").write_text(text)
                ref = plan["template"]
                diff = difflib.unified_diff(Path(ref).read_text().splitlines(True), text.splitlines(True), ref,
                                            "stage-am/runs/%s/script.tcl" % rid, n=0)
                (d / "script.diff").write_text("".join(diff))
                plan.update({"id": rid, "tag": tag(rid), "script": str(d / "script.tcl"), "script_sha256": shs(text),
                             "engine_jobs": 8, "civ_tcl_sha256": CIV_TCL_SHA, "worktree": WT, "worktree_head": HEAD,
                             "load_tcl": load_of(plan["case"]), "load_tcl_sha256": sha(load_of(plan["case"])),
                             "tool_sha256": sha(__file__)})
                (d / "plan.json").write_text(json.dumps(plan, indent=1, sort_keys=True) + "\n")
            st = "built"
        elif st == "built":
            if (d / "script.tcl").read_text() != text:
                raise SystemExit("%s: built script differs from re-derivation" % rid)
        if st == "built":
            ready.append(rid)
    print(json.dumps({"ready": ready}))


# ---- collection --------------------------------------------------------------------------------------------------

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
    pp = Path(AM, "runs", rid, "plan.json")
    r = {"id": rid, "state": run_state(rid), "valid": None, "notes": []}
    if not pp.is_file():
        return r
    plan = json.load(open(pp))
    r.update({k: plan.get(k) for k in ("kind", "case", "helper", "set", "assumed_helpers", "limit_s")})
    D, t = AM + "/calls", plan["tag"]
    if r["state"] != "ended":
        return r
    call = json.load(open("%s/%s.call.json" % (D, t)))
    r["call"] = {k: call.get(k) for k in ("host", "start_utc", "end_utc", "runner_rc", "load_start", "gate_start")}
    n = r["notes"]
    try:
        res = json.loads(Path("%s/%s.runner.out" % (D, t)).read_text().strip().splitlines()[-1])
    except (OSError, ValueError, IndexError):
        res = None
    if not res or not res.get("run_dir"):
        n.append("no runner result")
        r["valid"] = False
        return r
    if res.get("outcome") != "completed" or res.get("returncode") != 0 or call.get("runner_rc") != 0:
        n.append("runner outcome %s rc %s" % (res.get("outcome"), res.get("returncode")))
    if call.get("worktree_head") != HEAD or call.get("worktree_clean") != "yes":
        n.append("worktree head/clean differs")
    rd = Path(res["run_dir"])
    r["run_dir"] = str(rd)
    man = json.loads((rd / "manifest.json").read_text())
    if man.get("script_sha256") != plan["script_sha256"] or man.get("script") != plan["script"]:
        n.append("manifest script differs from plan")
    if man.get("engine_jobs") != 8:
        n.append("engine_jobs %s" % man.get("engine_jobs"))
    con = (rd / "console.log").read_text(errors="replace") if (rd / "console.log").is_file() else ""
    vals = re.findall(r"^\s*proofgrid_max_jobs\s*=\s*(\S+)", con, re.M)
    if not vals or any(v != "8" for v in vals):
        n.append("console proofgrid_max_jobs %s" % vals)
    srcs = json.loads((rd / "sources.json").read_text())
    if [v for k, v in srcs.items() if k.endswith("/support/civ.tcl")] != [CIV_TCL_SHA]:
        n.append("civ.tcl sha256 differs")
    ev = jl(rd / "events.jsonl")
    ro = [e for e in ev if e.get("event") == "cti_rosters"]
    names = [a.split("::")[-1] for a in (ro[-1]["assumes"].split() if ro else [])]
    civ = sorted(x for x in names if x.startswith("civ_"))
    r["assume_roster_civ"] = civ
    if civ != sorted(plan["assumed_names"]) or len(names) - len(civ) != ENV_ASSUMES:
        n.append("assume roster differs from plan helpers + 5 environment assumptions")
    pol = [e for e in ev if e.get("event") == "proof_policy"]
    if not pol or pol[0].get("prove_time_limit") != "%ds" % plan["limit_s"]:
        n.append("proof_policy limit differs")
    if plan["kind"] == "recert":
        asserts = ro[-1]["asserts"].split() if ro else []
        if [a.split("::")[-1] for a in asserts if "civ_gh" in a] != ["civ_gh_1"]:
            n.append("assert roster lacks exactly civ_gh_1")
        p = [e for e in ev if e.get("event") == "property" and e.get("property") == "civ_gh_1"]
        r["helper_status"] = {"status": p[-1].get("status"), "time": p[-1].get("time"),
                              "engine": p[-1].get("engine")} if p else None
        if not p:
            n.append("no civ_gh_1 property event")
    else:
        r["runner_status"] = {PROPS[q]: e.get("status") for e in ev if e.get("event") == "property"
                              for q in PROPS if q in str(e.get("property", ""))}
        r["jasper_time"] = {PROPS[q]: e.get("time") for e in ev if e.get("event") == "property"
                            for q in PROPS if q in str(e.get("property", ""))}
        wp = "%s/%s.watch.jsonl" % (D, t)
        if os.path.isfile(wp):
            r["times"], r["time_meta"] = times(wp)
            if r["time_meta"].get("error"):
                n.append(r["time_meta"]["error"])
            elif r["time_meta"].get("run_dir") != str(rd):
                n.append("watcher run_dir != runner run_dir")
        else:
            n.append("no watcher file")
    r["valid"] = not n
    return r


def collect():
    ids = ["R-%s-c%d" % (c, k) for c in CASES for k in range(1, 7)] + \
          ["F-%s-%s" % (c, s) for c in CASES for s in ("S2", "S6")] + ["J-6", "J-7"]
    out = [one(i) for i in ids]
    cert = {c: certified(c) for c in CASES}
    print(json.dumps({"stage": "AM", "certified": cert, "runs": out}, indent=1, sort_keys=True))


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "ready":
        build_ready(True)
    elif cmd == "plan":
        build_ready(False)
    elif cmd == "collect":
        collect()
    else:
        sys.exit(__doc__)
