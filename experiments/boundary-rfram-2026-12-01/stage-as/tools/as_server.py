"""Stage AS server-side tool (Python 3.9, no third-party imports). No model call, no Jasper call.

Are Stage AQ's helper sets sufficient once time is not the limit, and does sharing them across instructions close
everything? (stage-as/PROTOCOL.md). Adapted from stage-ar/tools/ar_server.py (Stage AR's chained session; that file
is not edited). One Jasper session per run:

  A-<cell>   (bge-11, bge-12, jalr-8, jalr-9): the cell's case full design, the cell's own certified direct_global
             helpers assumed (assume lines byte for byte from the cell's final-shared/solve/script.tcl), both
             originals, 900 s.
  B-<t>      (add, xori, sw, jalr, andi, bge): pool = the certified direct_global helpers of every Stage AQ cell of a
             different instruction, exact duplicates dropped, fixed order; chained re-certification on t's full design
             (assert, 60 s, in order, each under those already accepted; accepted = assumed), then both originals,
             900 s.
  C1-bge, C2-bge: bge full design; Stage AN A-bge-F's 21 assume lines (byte for byte) assumed; then one alignment
             helper (C1 jalr-8 h_debug_pc_aligned, C2 sw-8 h_debug_pc_word_aligned) re-certified (60 s, under the 21)
             and assumed if proven; then both originals, 900 s.

  python3 -I as_server.py ready     build every run not yet built; print ready-and-not-launched ids (JSON)
  python3 -I as_server.py plan      dry: print what `ready` would build; writes nothing
  python3 -I as_server.py pools     print the helpers, the excluded kinds and the pools (JSON)
  python3 -I as_server.py collect   one JSON document: every run, validity and outcome
"""
import calendar, hashlib, json, os, re, sys, time
from pathlib import Path

try:
    FP = os.environ.get("CIV_SITE_ROOT") or open(os.path.expanduser("~/.civ_site_root")).read().strip()
except OSError:
    FP = ""
if not FP.startswith("/"):
    raise SystemExit("set CIV_SITE_ROOT (or ~/.civ_site_root) to the absolute project root on the hosts")
A = FP + "/artifacts/boundary-rfram-20261201"
AS = A + "/stage-as"
BGE7 = A + "/stage-ag/global/bge-7/ag-g-bge-7"
T_FINAL = BGE7 + "/batch3/retry/script.tcl"
T_FINAL_SHA = "002452bddc0690228028a94f0319dd4c6790d5d8afde1e5ce962e0f155518a2e"
AN_BGE_F = A + "/stage-an/runs/A-bge-F/script.tcl"
AN_BGE_F_SHA = "1a78359e9bd36a9d2b5d965f1f05572d7fe0eba42f667d1d10bf8ec6b298a3c1"
CIV_TCL_SHA = "8773f23a1f72cdcd57c36f0273b7a58ba02edd155f6add4b8d781092f13ae59d"
HEAD = "bd91ea3f5e1bf25a84f1f51ebffb3dd3a3a3230c"
WT = FP + "/worktrees/rfram-stageag-bd91ea3"
CELLS = ["bge-11", "bge-12", "bge-13", "jalr-8", "jalr-9", "sw-8", "add-8"]   # fixed pool order
A_CELLS = ["bge-11", "bge-12", "jalr-8", "jalr-9"]
B_TARGETS = ["add", "xori", "sw", "jalr", "andi", "bge"]
C_EXTRA = {"C1": ("jalr-8", "h_debug_pc_aligned"), "C2": ("sw-8", "h_debug_pc_word_aligned")}
ROUND = {None: 1, "root": 1, "child": 2, "batch3": 3}
FINAL_LIMIT = 900
HELPER_LIMIT = 60
ENV_ASSUMES = 5
PROPS = {"o_rd_wdata_match": "RD", "o_pc_wdata_match": "PC"}
V = re.compile(r'INFO \(IPF05\d\): \d+\.\d+\.(\w+): The property "[^"]*\.(o_rd_wdata_match|o_pc_wdata_match)" '
               r'was (proven|covered|violated|unreachable)[^0-9]*([0-9.]+) s')
ASSUME = re.compile(r"^assume -name (\S+) \{(.*)\}\n$")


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


def cell_dir(cell):
    return A + "/stage-aq/global/%s/aq-g-%s" % (cell, cell)


def aq_helpers():
    """(kept, excluded): every certificate of the seven Stage AQ cells in stored order. kept = kind direct_global,
    with the assume line byte for byte from the cell's final-shared/solve/script.tcl (checked equal to the
    certificate expression)."""
    kept, excl = [], []
    for cell in CELLS:
        d = cell_dir(cell)
        req = json.load(open(d + "/final-shared/request.json"))
        lines = {}
        for l in open(d + "/final-shared/solve/script.tcl").read().splitlines(True):
            m = ASSUME.match(l)
            if m and m.group(1).startswith("civ_gh_cert_"):
                lines[m.group(1)] = (l, m.group(2))
        last = 0
        for i, c in enumerate(req["certificates"], 1):
            rec = {"cell": cell, "case": cell.rsplit("-", 1)[0], "index": i, "assume": c.get("assume"),
                   "candidate_id": c.get("candidate_id"), "batch": c.get("batch"),
                   "round": ROUND.get(c.get("batch")), "kind": c.get("kind"), "expression": c["expression"]}
            if rec["round"] is None or rec["round"] < last:
                raise SystemExit("%s %s: round order" % (cell, c.get("assume")))
            last = rec["round"]
            if c.get("kind") != "direct_global":
                excl.append(rec)
                continue
            if c["assume"] not in lines or lines[c["assume"]][1] != c["expression"]:
                raise SystemExit("%s %s: script line differs from certificate" % (cell, c["assume"]))
            rec["line"] = lines[c["assume"]][0]
            kept.append(rec)
    return kept, excl


def an_bge_lines():
    if sha(AN_BGE_F) != AN_BGE_F_SHA:
        raise SystemExit("Stage AN A-bge-F script sha differs")
    ls = [l for l in open(AN_BGE_F).read().splitlines(True) if l.startswith("assume -name civ_gp_")]
    if len(ls) != 21:
        raise SystemExit("Stage AN A-bge-F: %d civ_gp assume lines, expected 21" % len(ls))
    return ls


def pool_b(t):
    hs = [h for h in aq_helpers()[0] if h["case"] != t]
    seen, out, dup = {}, [], []
    for h in hs:
        src = "%s/%s" % (h["cell"], h["candidate_id"])
        if h["expression"] in seen:
            dup.append({"helper": src, "same_as": seen[h["expression"]]})
            continue
        seen[h["expression"]] = src
        out.append(h)
    return out, dup


CF = r'''proc civ_cf_now {} {return [exec date +%s%3N]}
proc civ_cf_mark {mark args} {
    civ::emit [dict create event cf_mark mark $mark epoch_ms [civ_cf_now] {*}$args]
}
proc civ_cf_determined {args} {
    catch {
        set property [lindex $args 1]
        set record [dict create event cf_determined arguments $args property $property epoch_ms [civ_cf_now]]
        if {[catch {get_property_info $property} info]} {
            dict set record info_error $info
        } else {
            foreach key {status validity_status time engine trace_length} {
                if {[dict exists $info $key]} {dict set record $key [dict get $info $key]}
            }
        }
        civ::emit $record
    }
}
'''


def spec(rid):
    """(part, case, pre_lines, pool, extra plan)."""
    if rid.startswith("A-"):
        cell = rid[2:]
        own = [h for h in aq_helpers()[0] if h["cell"] == cell]
        return "A", cell.rsplit("-", 1)[0], [h["line"] for h in own], [], {
            "cell": cell, "assumed_helpers": ["%s/%s" % (cell, h["candidate_id"]) for h in own]}
    if rid.startswith("B-"):
        t = rid[2:]
        p, dup = pool_b(t)
        return "B", t, [], p, {"dropped_duplicates": dup}
    k = rid.split("-")[0]
    cell, cid = C_EXTRA[k]
    h = [x for x in aq_helpers()[0] if x["cell"] == cell and x["candidate_id"] == cid]
    if len(h) != 1:
        raise SystemExit("%s: helper %s/%s not found once" % (rid, cell, cid))
    return "C", "bge", an_bge_lines(), h, {"assumed_helpers": ["stage-an A-bge-F %s" % ASSUME.match(l).group(1)
                                                              for l in an_bge_lines()]}


def derive(rid):
    if sha(T_FINAL) != T_FINAL_SHA:
        raise SystemExit("final template sha differs")
    part, case, pre, pool, extra = spec(rid)
    t = Path(T_FINAL).read_text().splitlines(True)
    if not t[0].startswith('source "') or not t[13].startswith("civ::emit [dict create event h_rosters phase connected"):
        raise SystemExit("template header differs")
    head = ['source "%s"\n' % load_of(case)] + t[1:14]
    body = [CF, "set civ_as_t0 [civ_cf_now]\n",
            "civ::emit [dict create event cf_mark mark script_start epoch_ms $civ_as_t0]\n"] + head
    body.append("civ::emit [dict create event as_run id %s part %s target %s pre %d pool %d]\n"
                % (rid, part, case, len(pre), len(pool)))
    body += pre
    for i, h in enumerate(pool, 1):
        e = "{%s}" % h["expression"]
        src = "%s/%s" % (h["cell"], h["candidate_id"])
        body += [
            "assert -name civ_as_h%d %s\n" % (i, e),
            "set_prove_time_limit %ds\n" % HELPER_LIMIT,
            "civ_cf_mark helper_start index %d source %s\n" % (i, src),
            "civ::prove civ_as_h%d pool_helper\n" % i,
            "set civ_as_s [get_property_info -list status civ_as_h%d]\n" % i,
            "civ_cf_mark helper_end index %d source %s status $civ_as_s\n" % (i, src),
            "if {$civ_as_s eq {proven}} {assume -name civ_as_a%d %s}\n" % (i, e),
        ]
    body += [
        "civ::emit [dict create event cti_rosters asserts [get_property_list -include {type assert}] assumes "
        "[get_property_list -include {type assume}]]\n",
        "set_prove_time_limit %ds\n" % FINAL_LIMIT,
        "civ::emit [dict create event proof_policy purpose as_final prove_time_limit [get_prove_time_limit] "
        "engine_mode [get_engine_mode]]\n",
        "civ_cf_mark prove_start\n",
        "set civ_reason [prove -property $original_targets -on_determined civ_cf_determined]\n",
        "civ_cf_mark prove_end result $civ_reason\n",
        "foreach civ_t $original_targets {civ::record $civ_t connected $civ_reason}\n",
        "report -json -file helper-native.json\n",
    ]
    text = "".join(body)
    if re.search(r"^\s*stopat ", text, re.M):
        raise SystemExit("stopat in script")
    plan = {"part": part, "case": case, "pre_names": [ASSUME.match(l).group(1) for l in pre],
            "pool": ["%s/%s" % (h["cell"], h["candidate_id"]) for h in pool], "pool_size": len(pool),
            "helper_limit_s": HELPER_LIMIT, "limit_s": FINAL_LIMIT,
            "watchdog_s": FINAL_LIMIT + HELPER_LIMIT * len(pool) + 240,
            "template": T_FINAL, "template_sha256": T_FINAL_SHA, "load_tcl": load_of(case)}
    plan.update(extra)
    return text, plan


def all_ids():
    return ["A-%s" % c for c in A_CELLS] + ["C1-bge", "C2-bge"] + ["B-%s" % t for t in B_TARGETS]


def tag(rid):
    return "as-" + rid


def run_state(rid):
    D = AS + "/calls/" + tag(rid)
    if os.path.exists(D + ".call.json"):
        return "ended"
    if os.path.exists(D + ".call.started"):
        return "running"
    if os.path.exists(AS + "/runs/%s/plan.json" % rid):
        return "built"
    return "none"


def build_ready(write):
    ready = []
    for rid in all_ids():
        text, plan = derive(rid)
        st = run_state(rid)
        dd = Path(AS, "runs", rid)
        if st == "none":
            if write:
                dd.mkdir(parents=True, exist_ok=False)
                (dd / "script.tcl").write_text(text)
                plan.update({"id": rid, "tag": tag(rid), "script": str(dd / "script.tcl"), "script_sha256": shs(text),
                             "engine_jobs": 8, "civ_tcl_sha256": CIV_TCL_SHA, "worktree": WT, "worktree_head": HEAD,
                             "load_tcl_sha256": sha(plan["load_tcl"]), "tool_sha256": sha(__file__)})
                (dd / "plan.json").write_text(json.dumps(plan, indent=1, sort_keys=True) + "\n")
            st = "built"
        elif st == "built":
            if (dd / "script.tcl").read_text() != text:
                raise SystemExit("%s: built script differs from re-derivation" % rid)
        if st == "built":
            ready.append(rid)
    print(json.dumps({"ready": ready}))


def iso_epoch(s):
    s = s.replace("+00:00", "").rstrip("Z")
    main, _, frac = s.partition(".")
    return calendar.timegm(time.strptime(main, "%Y-%m-%dT%H:%M:%S")) + (float("0." + frac) if frac else 0.0)


def watcher(wp, run_dir):
    """Stage AN reading: verdict line seen - IPF036 seen (elapsed). Only meaningful when the final is the session's
    first proof (Part A); the sidecar stops at the first IPF059."""
    rows = jl(wp)
    t36 = next((r["t"] for r in rows if r.get("event") == "log" and "IPF036" in r.get("line", "")), None)
    run = next((r.get("run_dir") for r in rows if r.get("event") == "run_dir"), None)
    if t36 is None:
        return {"error": "no IPF036 line"}
    res = {}
    for r in rows:
        m = r.get("event") == "log" and V.search(r.get("line", ""))
        if m and PROPS[m.group(2)] not in res:
            res[PROPS[m.group(2)]] = {"s": round(r["t"] - t36, 2), "status": m.group(3),
                                      "engine_local": float(m.group(4))}
    return {"times": res, "run_dir_ok": run == run_dir}


def one(rid):
    pp = Path(AS, "runs", rid, "plan.json")
    r = {"id": rid, "state": run_state(rid), "valid": None, "notes": []}
    if not pp.is_file():
        return r
    plan = json.load(open(pp))
    r.update({k: plan.get(k) for k in ("part", "case", "cell", "pool", "pool_size", "pre_names", "assumed_helpers",
                                       "dropped_duplicates")})
    D, t = AS + "/calls", plan["tag"]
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
        n.append("console proofgrid_max_jobs %s" % sorted(set(vals)))
    srcs = json.loads((rd / "sources.json").read_text())
    if [v for k, v in srcs.items() if k.endswith("/support/civ.tcl")] != [CIV_TCL_SHA]:
        n.append("civ.tcl sha256 differs")
    ev = jl(rd / "events.jsonl")
    start = iso_epoch(man["created_utc"]) + float(man.get("queue_seconds") or 0.0)
    marks = {e.get("mark"): float(e["epoch_ms"]) / 1000.0 for e in ev if e.get("event") == "cf_mark" and "index" not in e}
    r["queue_s"] = round(float(man.get("queue_seconds") or 0.0), 2)
    hs = [e for e in ev if e.get("event") == "cf_mark" and e.get("mark") == "helper_end"]
    hstart = {int(e["index"]): float(e["epoch_ms"]) for e in ev if e.get("event") == "cf_mark"
              and e.get("mark") == "helper_start"}
    r["helpers"] = [{"index": int(e["index"]), "source": e["source"], "status": e["status"],
                     "s": round((float(e["epoch_ms"]) - hstart.get(int(e["index"]), float(e["epoch_ms"]))) / 1000.0, 2)}
                    for e in hs]
    r["accepted"] = [h["source"] for h in r["helpers"] if h["status"] == "proven"]
    r["dropped"] = [(h["source"], h["status"]) for h in r["helpers"] if h["status"] != "proven"]
    if [h["index"] for h in r["helpers"]] != list(range(1, plan["pool_size"] + 1)):
        n.append("helper events do not cover the pool in order")
    ro = [e for e in ev if e.get("event") == "cti_rosters"]
    names = [a.split("::")[-1] for a in (ro[-1]["assumes"].split() if ro else [])]
    civ = sorted(x for x in names if x.startswith("civ_"))
    want = sorted(list(plan["pre_names"]) + ["civ_as_a%d" % h["index"] for h in r["helpers"] if h["status"] == "proven"])
    r["assumed_n"] = len(civ)
    if not ro or civ != want or len(names) - len(civ) != ENV_ASSUMES:
        n.append("final assume roster differs from plan + accepted + 5 environment assumptions")
    if ro and [a for a in ro[-1]["asserts"].split() if "civ_" in a and "civ_as_h" not in a]:
        n.append("unexpected assert in roster")
    pol = [e for e in ev if e.get("event") == "proof_policy" and e.get("purpose") == "as_final"]
    if not pol or pol[-1].get("prove_time_limit") != "%ds" % FINAL_LIMIT:
        n.append("final proof_policy limit differs")
    r["pool_phase_s"] = round(marks["prove_start"] - start, 2) if "prove_start" in marks else None
    st = {PROPS[q]: e.get("status") for e in ev if e.get("event") == "property"
          for q in PROPS if q in str(e.get("property", ""))}
    jt = {PROPS[q]: e.get("time") for e in ev if e.get("event") == "property"
          for q in PROPS if q in str(e.get("property", ""))}
    if sorted(st) != ["PC", "RD"]:
        n.append("no property events for both originals")
    det = {}
    for e in ev:
        if e.get("event") == "cf_determined":
            for q in PROPS:
                if q in str(e.get("property", "")) and PROPS[q] not in det:
                    det[PROPS[q]] = {"status": e.get("status"), "epoch": float(e["epoch_ms"]) / 1000.0}
    w = watcher("%s/%s.watch.jsonl" % (D, t), str(rd)) if plan["part"] == "A" else None
    if w is not None and (w.get("error") or not w.get("run_dir_ok")):
        n.append("watcher: %s" % (w.get("error") or "run_dir differs"))
    r["result"] = {}
    for k in ("RD", "PC"):
        x = {"status": st.get(k), "jasper_s": jt.get(k), "proved": st.get(k) == "proven"}
        if k in det and "prove_start" in marks:
            x["final_s"] = round(det[k]["epoch"] - marks["prove_start"], 2)
            x["session_s"] = round(det[k]["epoch"] - start, 2)
        if w and w.get("times", {}).get(k):
            x["watch_s"] = w["times"][k]["s"]
        if x["proved"] and "final_s" not in x:
            n.append("%s proven but no determination stamp" % k)
        r["result"][k] = x
    r["valid"] = not n
    return r


def pools_doc():
    kept, excl = aq_helpers()
    per = {c: [h["candidate_id"] for h in kept if h["cell"] == c] for c in CELLS}
    pools = {}
    for t in B_TARGETS:
        p, d = pool_b(t)
        pools[t] = {"size": len(p), "dropped": d, "offered_before_dedup": len(p) + len(d),
                    "pool": ["%s/%s" % (h["cell"], h["candidate_id"]) for h in p]}
    return {"per_cell": per, "per_cell_n": {c: len(v) for c, v in per.items()}, "excluded_kinds": excl,
            "b_pools": pools, "c_pre": [ASSUME.match(l).group(1) for l in an_bge_lines()],
            "c_extra": {k: "%s/%s" % v for k, v in C_EXTRA.items()}}


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "ready":
        build_ready(True)
    elif cmd == "plan":
        build_ready(False)
    elif cmd == "pools":
        print(json.dumps(pools_doc(), indent=1, sort_keys=True))
    elif cmd == "collect":
        print(json.dumps({"stage": "AS", "runs": [one(s) for s in all_ids()], "pools": pools_doc()},
                         indent=1, sort_keys=True))
    else:
        sys.exit(__doc__)
