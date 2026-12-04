"""Stage AN server-side tool (Python 3.9, no third-party imports). No model call, no Jasper call.

Three parts (stage-an/PROTOCOL.md), adapted from stage-am/tools/am_server.py (Stage AM; that file is not edited):
  C  full design, one bge-7 helper alone (c2 or c5), 300 s           run ids C-<case>-c2, C-<case>-c5
  B  Cut 1 model (stopat wrapper.uut.rf_ram.o_rdata + the template's certified contract), stored M3 cut-final
     script with its helper block replaced by S2 or S6, 900 s       run ids B-<case>-S2, B-<case>-S6
  A  leave-one-out pool of draw-5 BH helpers: re-certification on the target's full design (60 s each, fixed
     order, chained), then one final assuming the re-certified pool, 1,800 s
                                                                     run ids A-<t>-pNN, A-<t>-F
Scripts are derived lazily: a run's script is written only when the runs it depends on have ended.

  python3 -I an_server.py ready     build every ready run not yet built; print ready-and-not-launched ids (JSON)
  python3 -I an_server.py plan      dry: print what `ready` would build now; writes nothing
  python3 -I an_server.py pools     print the Part A pools (JSON); writes nothing
  python3 -I an_server.py collect   one JSON document: every run, its state, validity reasons and outcome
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
AN = A + "/stage-an"
BGE7 = A + "/stage-ag/global/bge-7/ag-g-bge-7"
T_PROOF = BGE7 + "/batch3/h-proof-h_pc_aligned/script.tcl"
T_PROOF_SHA = "bf463dad2b66de61a2e2e68689394ed74c35dd396e944428bd45e5edb3491477"
T_FINAL = BGE7 + "/batch3/retry/script.tcl"
T_FINAL_SHA = "002452bddc0690228028a94f0319dd4c6790d5d8afde1e5ce962e0f155518a2e"
H_SRC = BGE7 + "/final-shared/solve/script.tcl"
CIV_TCL_SHA = "8773f23a1f72cdcd57c36f0273b7a58ba02edd155f6add4b8d781092f13ae59d"
HEAD = "bd91ea3f5e1bf25a84f1f51ebffb3dd3a3a3230c"
WT = FP + "/worktrees/rfram-stageag-bd91ea3"
CASES9 = ["add", "xori", "srai", "jalr", "sw", "bge", "andi", "sb", "slt"]
C_CASES = ["add", "xori", "sw", "jalr", "andi"]
A_TARGETS = ["add", "xori", "sw", "jalr", "andi", "bge"]
HELPERS = {1: "h_retire_frame", 2: "h_counter_fetch_idle", 3: "h_decode_tracks_rvfi_insn",
           4: "h_pc_shift_alignment", 5: "h_pc_aligned", 6: "h_pc_aligned_shift"}
SETS = {"S2": [2, 5], "S6": [1, 2, 3, 4, 5, 6]}
CUT = {  # case: (stored M3 cut-final directory, script sha256)
    "add": (A + "/stage-ae/con/finals-m2c/ae-c-add-5-cut-1394s",
            "be820dee2168343db33cc9a9a1d3155d1e199c960c52c7a87797ae6004096dff"),
    "xori": (A + "/stage-ae/con/finals-m2c/ae-c-xori-5-cut-1279s",
             "969ebb8a25c949905a39d71f3eb98a9819fe9e6c32f4da75352cb042772846af"),
    "srai": (A + "/stage-ae/con/finals-m2c/ae-c-srai-5-cut-1314s",
             "0fb73395c19aa9d64f3039f728a6dd4862b12a6be0a45fcb54a8d9cf2ffa1180"),
    "jalr": (A + "/stage-ae/con/finals-m2c/ae-c-jalr-5-cut-1359s",
             "3f1914472514a5b1acaa485de0bcfde8178c27403be2568dbcd08e317a9d9171"),
    "sw": (A + "/stage-ag/con/finals-m2c/ag-c-sw-6-cut-1515s",
           "2788210d4cfe79c9957613ea43c738acfcd6465457a36c77ca6d277b60765355"),
    "bge": (A + "/stage-ae/con/finals-m2c/ae-c-bge-5-cut-1346s",
            "7ef27c420206d6b4020e19baa14afe907ec39b0effea2fbd813b16c56ada5929"),
    "andi": (A + "/stage-u/con/finals-m2c/ru-c-andi-2-cut-1275s",
             "af119ab8269e0c8bfa759a08b5b4a86e42c8442d21409c986d4d118157e696f6"),
    "sb": (A + "/stage-ae/con/finals-m2c/ae-c-sb-5-cut-1257s",
           "c0e375d9e4417f83042dbb1783f0f6744044293186fff083c6461b13949d86d8"),
    "slt": (A + "/stage-ae/con/finals-m2c/ae-c-slt-5-cut-1295s",
            "f4e253f7e03780fa329df59677b36cdbb21f664664c2dae50dbc36d8933bf1d5"),
}
STOPAT_LINE = "foreach civ_port $civ_outputs { stopat ${civ_inst}.$civ_port }\n"
CUT_STOPATS = "wrapper.uut.rf_ram.o_rdata"
ENV_ASSUMES = 5
PROPS = {"o_rd_wdata_match": "RD", "o_pc_wdata_match": "PC"}
V = re.compile(r'INFO \(IPF05\d\): \d+\.\d+\.(\w+): The property "[^"]*\.(o_rd_wdata_match|o_pc_wdata_match)" '
               r'was (proven|covered|violated|unreachable)[^0-9]*([0-9.]+) s')
LIMIT = {"C": 300, "B": 900, "AF": 1800, "AR": 60}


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


def name_of(line):
    return re.match(r"^assume -name (\S+) ", line).group(1)


def swap_load(lines, case):
    if not lines[0].startswith('source "') or not lines[0].rstrip().endswith('/job/prepared/load.tcl"'):
        raise SystemExit("template line 1 is not the load line")
    return ['source "%s"\n' % load_of(case)] + lines[1:]


# ---- Part A pools -------------------------------------------------------------------------------------------------

def draw5(case):
    """[(case, n, candidate_id, assume line renamed civ_gp_<case>_<n>)] of the draw-5 BH direct_global certificates,
    in stored order. The expression is taken byte for byte from the cell's stored shared-final script."""
    d = A + "/stage-ae/global/%s-5/ae-g-%s-5/final-shared" % (case, case)
    req = json.load(open(d + "/request.json"))
    lines = {name_of(l): l for l in Path(d + "/solve/script.tcl").read_text().splitlines(True)
             if l.startswith("assume -name civ_gh_cert_")}
    out = []
    for c in req.get("certificates", []):
        if c.get("kind") != "direct_global":
            continue
        l = lines[c["assume"]]
        if expr(l) != "{%s}" % c["expression"]:
            raise SystemExit("%s %s: script expression differs from certificate" % (case, c["assume"]))
        n = int(c["assume"].rsplit("_", 1)[1])
        out.append((case, n, c["candidate_id"],
                    l.replace("assume -name %s " % c["assume"], "assume -name civ_gp_%s_%d " % (case, n), 1)))
    return out


def pool(t):
    """(pool, dropped duplicates) for target t: helpers of the eight other cases, exact duplicates dropped."""
    seen, out, dup = {}, [], []
    for c in CASES9:
        if c == t:
            continue
        for h in draw5(c):
            e = expr(h[3])
            if e in seen:
                dup.append({"helper": "%s/%s" % (c, h[2]), "same_as": seen[e]})
                continue
            seen[e] = "%s/%s" % (c, h[2])
            out.append(h)
    return out, dup


def own_exprs(t):
    return {expr(h[3]) for h in draw5(t)}


# ---- derivations ------------------------------------------------------------------------------------------------

def derive_proof(case, assert_expr, assumed_lines, extra):
    if sha(T_PROOF) != T_PROOF_SHA:
        raise SystemExit("proof template sha differs")
    t = swap_load(Path(T_PROOF).read_text().splitlines(True), case)
    ai = [i for i, l in enumerate(t) if l.startswith("assert -name civ_gh_1 ")]
    if len(ai) != 1 or not t[ai[0] + 1].startswith("civ::emit [dict create event cti_rosters"):
        raise SystemExit("proof template assert line not found")
    new = t[:ai[0]] + list(assumed_lines) + ["assert -name civ_gh_1 %s\n" % assert_expr] + t[ai[0] + 1:]
    text = "".join(new)
    if re.search(r"^\s*stopat ", text, re.M) or "set_prove_time_limit 60s\n" not in text:
        raise SystemExit("proof script check failed")
    plan = {"kind": "recert", "case": case, "assumed_names": [name_of(l) for l in assumed_lines], "limit_s": 60,
            "watchdog_s": 150, "template": T_PROOF, "template_sha256": T_PROOF_SHA, "load_tcl": load_of(case)}
    plan.update(extra)
    return text, plan


def derive_full(case, add, limit, extra):
    if sha(T_FINAL) != T_FINAL_SHA:
        raise SystemExit("final template sha differs")
    t = swap_load(Path(T_FINAL).read_text().splitlines(True), case)
    gh = [i for i, l in enumerate(t) if l.startswith("assume -name civ_gh_cert_")]
    if len(gh) != 6 or gh != list(range(gh[0], gh[0] + 6)):
        raise SystemExit("final template helper block not found")
    new = t[:gh[0]] + list(add) + t[gh[-1] + 1:]
    if new.count("set_prove_time_limit 60s\n") != 1:
        raise SystemExit("final template limit line")
    new = [("set_prove_time_limit %ds\n" % limit if l == "set_prove_time_limit 60s\n" else l) for l in new]
    text = "".join(new)
    if re.search(r"^\s*stopat ", text, re.M) or len(re.findall(r"^set civ_reason \[prove ", text, re.M)) != 1:
        raise SystemExit("final script check failed")
    names = [name_of(l) for l in add]
    if re.findall(r"^assume -name (civ_\S+) ", text, re.M) != names:
        raise SystemExit("final assume names differ")
    plan = {"kind": "final", "case": case, "assumed_names": names, "limit_s": limit, "watchdog_s": limit + 120,
            "template": T_FINAL, "template_sha256": T_FINAL_SHA, "load_tcl": load_of(case)}
    plan.update(extra)
    return text, plan


def derive_cut(case, s):
    d, want = CUT[case]
    src = d + "/cut/script.tcl"
    if sha(src) != want:
        raise SystemExit("cut template sha differs: %s" % case)
    t = Path(src).read_text().splitlines(True)
    ih = [i for i, l in enumerate(t) if l.startswith("assume -name civ_ih_")]
    lo, hi = ih[0], ih[-1] + 2
    for i in range(lo, hi, 2):
        n = name_of(t[i])
        if not n.startswith("civ_ih_") or t[i + 1] != "civ::emit [dict create event h_imported_helper name %s]\n" % n:
            raise SystemExit("%s: helper block is not assume/emit pairs" % case)
    if not t[hi].startswith("civ::emit [dict create event h_assumes "):
        raise SystemExit("%s: helper block not followed by h_assumes" % case)
    H = helper_lines()
    add = []
    for k in SETS[s]:
        add += [H[k], "civ::emit [dict create event h_imported_helper name civ_gh_cert_%d]\n" % k]
    new = t[:lo] + add + t[hi:]
    lim = [i for i, l in enumerate(new) if re.match(r"^set_prove_time_limit \d+s\n$", l)]
    if len(lim) != 1:
        raise SystemExit("%s: limit line" % case)
    new[lim[0]] = "set_prove_time_limit 900s\n"
    text = "".join(new)
    if (text.count(STOPAT_LINE) != 1 or "set civ_inst {wrapper.uut.rf_ram}\n" not in text
            or "set civ_outputs {o_rdata}\n" not in text):
        raise SystemExit("%s: cut lines differ" % case)
    contracts = re.findall(r"^assume -name (civ_hc_\S+) ", text, re.M)
    names = re.findall(r"^assume -name (civ_\S+) ", text, re.M)
    if names != contracts + ["civ_gh_cert_%d" % k for k in SETS[s]]:
        raise SystemExit("%s: assume names differ" % case)
    plan = {"kind": "cut", "case": case, "set": s, "set_members": SETS[s], "assumed_names": names,
            "contract_names": contracts, "assumed_helpers": [HELPERS[k] for k in SETS[s]], "limit_s": 900,
            "watchdog_s": 1020, "template": src, "template_sha256": want,
            "load_tcl": re.match(r'^source "(.*)"\n$', t[0]).group(1)}
    return text, plan


# ---- state -------------------------------------------------------------------------------------------------------

def tag(rid):
    return "an-" + rid


def run_state(rid):
    D = AN + "/calls/" + tag(rid)
    if os.path.exists(D + ".call.json"):
        return "ended"
    if os.path.exists(D + ".call.started"):
        return "running"
    if os.path.exists(AN + "/runs/%s/plan.json" % rid):
        return "built"
    return "none"


_one_cache = {}


def recert_result(rid):
    """'proven' / 'cex' / 'undetermined' / 'invalid' for an ended re-certification run, else None."""
    if run_state(rid) != "ended":
        return None
    if rid not in _one_cache:
        _one_cache[rid] = one(rid)
    r = _one_cache[rid]
    if not r["valid"]:
        return "invalid"
    return (r.get("helper_status") or {}).get("status") or "invalid"


def a_chain(t):
    """[(rid, pool entry, status or None)] for target t, in pool order."""
    p, _ = pool(t)
    return [("A-%s-p%02d" % (t, i + 1), h, recert_result("A-%s-p%02d" % (t, i + 1))) for i, h in enumerate(p)]


def schedule():
    """[(rid, text, plan)] of every run whose inputs are complete, in priority order (C, B, A)."""
    out = []
    H = helper_lines()
    for case in C_CASES:
        for k in (2, 5):
            text, plan = derive_full(case, [H[k]], LIMIT["C"], {"part": "C", "helper": HELPERS[k],
                                                                "assumed_helpers": [HELPERS[k]]})
            out.append(("C-%s-c%d" % (case, k), text, plan))
    for case in CASES9:
        for s in ("S2", "S6"):
            text, plan = derive_cut(case, s)
            plan["part"] = "B"
            out.append(("B-%s-%s" % (case, s), text, plan))
    finals = []
    for t in A_TARGETS:
        ch = a_chain(t)
        for i, (rid, h, st) in enumerate(ch):
            if all(x[2] is not None for x in ch[:i]):
                assumed = [x[1][3] for x in ch[:i] if x[2] == "proven"]
                text, plan = derive_proof(t, expr(h[3]), assumed,
                                          {"part": "A", "target": t, "helper": "%s/%s" % (h[0], h[2]),
                                           "helper_source": "ae-g-%s-5 civ_gh_cert_%d" % (h[0], h[1]),
                                           "pool_index": i + 1, "pool_size": len(ch)})
                out.append((rid, text, plan))
        if ch and all(x[2] is not None for x in ch):
            ok = [x for x in ch if x[2] == "proven"]
            if ok:
                text, plan = derive_full(t, [x[1][3] for x in ok], LIMIT["AF"],
                                         {"part": "A", "target": t,
                                          "assumed_helpers": ["%s/%s" % (x[1][0], x[1][2]) for x in ok],
                                          "pool_size": len(ch)})
                finals.append(("A-%s-F" % t, text, plan))
    return out + finals


def build_ready(write):
    ready = []
    for rid, text, plan in schedule():
        st = run_state(rid)
        d = Path(AN, "runs", rid)
        if st == "none":
            if write:
                d.mkdir(parents=True, exist_ok=False)
                (d / "script.tcl").write_text(text)
                ref = plan["template"]
                diff = difflib.unified_diff(Path(ref).read_text().splitlines(True), text.splitlines(True), ref,
                                            "stage-an/runs/%s/script.tcl" % rid, n=0)
                (d / "script.diff").write_text("".join(diff))
                plan.update({"id": rid, "tag": tag(rid), "script": str(d / "script.tcl"), "script_sha256": shs(text),
                             "engine_jobs": 8, "civ_tcl_sha256": CIV_TCL_SHA, "worktree": WT, "worktree_head": HEAD,
                             "load_tcl_sha256": sha(plan["load_tcl"]), "tool_sha256": sha(__file__)})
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
    pp = Path(AN, "runs", rid, "plan.json")
    r = {"id": rid, "state": run_state(rid), "valid": None, "notes": []}
    if not pp.is_file():
        return r
    plan = json.load(open(pp))
    r.update({k: plan.get(k) for k in ("kind", "part", "case", "target", "helper", "set", "assumed_helpers",
                                       "assumed_names", "limit_s", "pool_index", "pool_size", "helper_source")})
    D, t = AN + "/calls", plan["tag"]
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
    if plan["kind"] == "cut":
        ro = [e for e in ev if e.get("event") == "h_assumes"]
        names = [a.split("::")[-1] for a in (ro[-1]["assumes"].split() if ro else [])]
        cut = [e for e in ev if e.get("event") == "h_cut" and e.get("phase") == "after"]
        if not cut or cut[-1].get("stopats") != CUT_STOPATS or cut[-1].get("env_stopats"):
            n.append("stopat differs from %s" % CUT_STOPATS)
    else:
        ro = [e for e in ev if e.get("event") == "cti_rosters"]
        names = [a.split("::")[-1] for a in (ro[-1]["assumes"].split() if ro else [])]
    civ = sorted(x for x in names if x.startswith("civ_"))
    r["assume_roster_civ"] = civ
    if not ro or civ != sorted(plan["assumed_names"]) or len(names) - len(civ) != ENV_ASSUMES:
        n.append("assume roster differs from plan assumptions + 5 environment assumptions")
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
        if plan["kind"] == "cut":
            st = next((e.get("epoch_ms") for e in ev if e.get("event") == "cf_mark" and e.get("mark") == "prove_start"),
                      None)
            r["cf_seconds"] = {PROPS[q]: round((float(e["epoch_ms"]) - float(st)) / 1000.0, 2) for e in ev
                               if e.get("event") == "cf_determined" and st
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


def all_ids():
    ids = ["C-%s-c%d" % (c, k) for c in C_CASES for k in (2, 5)]
    ids += ["B-%s-%s" % (c, s) for c in CASES9 for s in ("S2", "S6")]
    for t in A_TARGETS:
        ids += ["A-%s-p%02d" % (t, i + 1) for i in range(len(pool(t)[0]))] + ["A-%s-F" % t]
    return ids


def pools_doc():
    d = {}
    for t in A_TARGETS:
        p, dup = pool(t)
        own = own_exprs(t)
        d[t] = {"pool": [{"index": i + 1, "source": "%s/%s" % (h[0], h[2]), "assume": name_of(h[3]),
                          "equals_own_helper": expr(h[3]) in own} for i, h in enumerate(p)],
                "dropped_duplicates": dup, "own_helpers": len(draw5(t))}
    return d


def collect():
    out = [one(i) for i in all_ids()]
    print(json.dumps({"stage": "AN", "runs": out, "pools": pools_doc()}, indent=1, sort_keys=True))


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "ready":
        build_ready(True)
    elif cmd == "plan":
        build_ready(False)
    elif cmd == "pools":
        print(json.dumps(pools_doc(), indent=1, sort_keys=True))
    elif cmd == "collect":
        collect()
    else:
        sys.exit(__doc__)
