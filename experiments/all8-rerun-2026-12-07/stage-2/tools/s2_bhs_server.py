"""All-8 rerun stage 2: BH-S sessions, server side (Python 3.9, no third-party imports). No model call, no Jasper call.

A copy of Stage AV's av_server.py (sha256 in pins.json; Stage AW's bhs_server.py imported that file and re-pointed it;
here it is copied, never imported). The session is Stage AV's exactly: derive() (the Stage AG template header with the
instruction's prepared load.tcl, pool helpers proved as assertions at 60 s each and assumed if proven, then RD and PC
with limit floor(1800 - T - used), determination stamps) and the checks of one(). Changes, of width or location only:
  * runs under artifacts/all8-rerun-20261207/stage-2/bhs (runs/, calls/); tag s2bhs-<id>; runner label a8s2-bhs-<tag>;
  * the runner is the worktree all8-rerun-20261207 (b5c2476) through s2_runner.py: 8 engine jobs (as before) and the
    native width readback, which one() now requires (start and end at 8) beside the manifest and console checks;
  * draws 21-26 (stage-1), T in {450, 600}; helpers.json / sessions.json written by s2_bhs_prep.py;
  * read only inputs from the stored artifacts, sha256 pinned or recorded: the Stage AG template
    (stage-ag/.../batch3/retry/script.tcl) and the instruction's prepared load.tcl of Stage AE draw 5 (as Stage AV);
  * rehearsal ids X-... read rehearsal-helpers.json and may carry "cap_s" (final limit min(1800 - T, cap)); the
    plan records it; never used for a registered id;
  * `verify-old`: re-derive Stage AW's stored draw-16/17 BH-S scripts from Stage AW's helpers.json (read only) and
    compare byte for byte.
The Stage AV docstring follows.

Stage AV server-side tool (Python 3.9, no third-party imports). No model call, no Jasper call.

A copy of stage-ar/tools/ar_server.py (sha256 recorded in plan.json as ar_tool_sha256) with paths and the run list
changed only. The session is Stage AR's exactly: derive(), the template, the load.tcl, the worktree bd91ea3, 8 engine
jobs, 60 s per pool helper, final limit floor(1800 - T - seconds used since script start), determination stamps, and
the validity checks of one(). The run list comes from sessions.json (written on the client by av_prep.py) instead of
all_specs(); helpers.json holds every draw's helpers (AR format).

  python3 -I av_server.py ready      build every listed run not yet built; print ready-and-not-launched ids (JSON)
  python3 -I av_server.py plan       dry: what `ready` would build; writes nothing
  python3 -I av_server.py collect    one JSON document: every listed run, validity and outcome
  python3 -I av_server.py verify-ar  re-derive every stored Stage AR run (P-d{1,2,5}-T{300,600}-*) from this
                                     helpers.json and compare with Stage AR's stored script.tcl byte for byte
  python3 -I av_server.py status     one line per listed run: state
Run ids: P-d<draw>-T<T>-<case>; rehearsals X-...
"""
import calendar, difflib, hashlib, json, os, re, sys, time
from pathlib import Path

try:
    FP = os.environ.get("CIV_SITE_ROOT") or open(os.path.expanduser("~/.civ_site_root")).read().strip()
except OSError:
    FP = ""
if not FP.startswith("/"):
    raise SystemExit("set CIV_SITE_ROOT (or ~/.civ_site_root) to the absolute project root on the hosts")
A = FP + "/artifacts/boundary-rfram-20261201"              # read only: template and load.tcl inputs
AR = FP + "/artifacts/all8-rerun-20261207/stage-2/bhs"     # every write of this tool goes here
AR_STORED = A + "/stage-ar"
HERE = os.path.dirname(os.path.abspath(__file__))
BGE7 = A + "/stage-ag/global/bge-7/ag-g-bge-7"
T_FINAL = BGE7 + "/batch3/retry/script.tcl"
T_FINAL_SHA = "002452bddc0690228028a94f0319dd4c6790d5d8afde1e5ce962e0f155518a2e"
CIV_TCL_SHA = "8773f23a1f72cdcd57c36f0273b7a58ba02edd155f6add4b8d781092f13ae59d"
HEAD = "b5c24768abec192d45da6302544593adfd7031ba"
WT = FP + "/worktrees/all8-rerun-20261207"
CASES9 = ["add", "xori", "srai", "jalr", "sw", "bge", "andi", "sb", "slt"]
DRAWS = [22, 23, 24, 25, 26, 27]           # draw 21 is void (stage-1 tool fault)
CUTOFFS = [450, 600]
ENGINE_JOBS = 8
BUDGET = 1800
HELPER_LIMIT = 60
AR_TOOL_SHA = "5afc2be46ced8369ec089309602ac6201a8c64112c6f43db11d2471d35aa93df"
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


def helpers(rehearsal=False):
    return json.load(open(os.path.join(HERE, "rehearsal-helpers.json" if rehearsal else "helpers.json")))["helpers"]


def pool(d, T, rehearsal=False):
    """(pool, dropped) for draw d and cut-off T: helpers certified at t_cert <= T in any of the nine cells of draw d,
    in case order and stored order; exact duplicate expressions dropped (first kept)."""
    hs = [h for h in helpers(rehearsal) if h["draw"] == d and h["t_cert"] <= T]
    hs.sort(key=lambda h: (CASES9.index(h["case"]), h["n"]))
    seen, out, dup = {}, [], []
    for h in hs:
        if h["expression"] in seen:
            dup.append({"helper": "%s/%s" % (h["case"], h["candidate_id"]), "same_as": seen[h["expression"]]})
            continue
        seen[h["expression"]] = "%s/%s" % (h["case"], h["candidate_id"])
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


def derive(d, T, case, rehearsal=False, cap=None):
    if cap is not None and not rehearsal:
        raise SystemExit("a final cap is for rehearsals only")
    if sha(T_FINAL) != T_FINAL_SHA:
        raise SystemExit("final template sha differs")
    t = Path(T_FINAL).read_text().splitlines(True)
    if not t[0].startswith('source "') or not t[13].startswith("civ::emit [dict create event h_rosters phase connected"):
        raise SystemExit("template header differs")
    head = ['source "%s"\n' % load_of(case)] + t[1:14]
    p, dup = pool(d, T, rehearsal)
    body = [CF, "set civ_ar_t0 [civ_cf_now]\n",
            "civ::emit [dict create event cf_mark mark script_start epoch_ms $civ_ar_t0]\n"] + head
    body.append("civ::emit [dict create event ar_pool draw %d cutoff %d target %s size %d]\n" % (d, T, case, len(p)))
    for i, h in enumerate(p, 1):
        e = "{%s}" % h["expression"]
        src = "%s/%s" % (h["case"], h["candidate_id"])
        body += [
            "assert -name civ_ar_h%d %s\n" % (i, e),
            "set_prove_time_limit %ds\n" % HELPER_LIMIT,
            "civ_cf_mark helper_start index %d source %s\n" % (i, src),
            "civ::prove civ_ar_h%d pool_helper\n" % i,
            "set civ_ar_s [get_property_info -list status civ_ar_h%d]\n" % i,
            "civ_cf_mark helper_end index %d source %s status $civ_ar_s\n" % (i, src),
            "if {$civ_ar_s eq {proven}} {assume -name civ_ar_a%d %s}\n" % (i, e),
        ]
    body += [
        "civ::emit [dict create event cti_rosters asserts [get_property_list -include {type assert}] assumes "
        "[get_property_list -include {type assume}]]\n",
        # limit for the originals = budget - T - seconds used since script start, at least 1 s

        "set civ_ar_used [expr {([civ_cf_now] - $civ_ar_t0) / 1000.0}]\n",
        "set civ_ar_lim [expr {int(floor(%d - $civ_ar_used))}]\n" % (BUDGET - T) if cap is None else
        "set civ_ar_lim [expr {min(%d, int(floor(%d - $civ_ar_used)))}]\n" % (int(cap), BUDGET - T),
        "if {$civ_ar_lim < 1} {set civ_ar_lim 1}\n",
        "set_prove_time_limit ${civ_ar_lim}s\n",
        "civ::emit [dict create event proof_policy purpose ar_final prove_time_limit [get_prove_time_limit] "
        "engine_mode [get_engine_mode] used_s $civ_ar_used]\n",
        "civ_cf_mark prove_start\n",
        "set civ_reason [prove -property $original_targets -on_determined civ_cf_determined]\n",
        "civ_cf_mark prove_end result $civ_reason\n",
        "foreach civ_t $original_targets {civ::record $civ_t connected $civ_reason}\n",
        "report -json -file helper-native.json\n",
    ]
    text = "".join(body)
    if re.search(r"^\s*stopat ", text, re.M):
        raise SystemExit("stopat in script")
    plan = {"kind": "pool", "draw": d, "cutoff": T, "case": case, "pool": ["%s/%s" % (h["case"], h["candidate_id"])
            for h in p], "pool_t_cert": [h["t_cert"] for h in p], "dropped_duplicates": dup, "pool_size": len(p),
            "final_budget_s": BUDGET - T, "helper_limit_s": HELPER_LIMIT, "watchdog_s": max(BUDGET - T, HELPER_LIMIT * len(p)) + 240,
            "limit_s": BUDGET - T if cap is None else min(BUDGET - T, int(cap)), "template": T_FINAL,
            "template_sha256": T_FINAL_SHA, "load_tcl": load_of(case), "rehearsal": rehearsal, "rehearsal_cap_s": cap}
    return text, plan


def all_specs():
    with open(os.path.join(HERE, "sessions.json")) as f:
        doc = json.load(f)
    for x in doc["run"]:
        if x["id"].startswith("X-") or x["draw"] not in DRAWS or x["T"] not in CUTOFFS or x.get("cap_s") is not None:
            raise SystemExit("sessions.json: %s is not a registered run (draws %s, T %s, no cap)" % (x["id"], DRAWS,
                                                                                                    CUTOFFS))
    for x in doc["rehearsals"]:
        if not x["id"].startswith("X-"):
            raise SystemExit("sessions.json: rehearsal id %s must start with X-" % x["id"])
    return [(x["id"], x["draw"], x["T"], x["case"]) for x in doc["rehearsals"] + doc["run"]]


def spec_extra(rid):
    with open(os.path.join(HERE, "sessions.json")) as f:
        doc = json.load(f)
    for x in doc["rehearsals"]:
        if x["id"] == rid:
            return True, x.get("cap_s")
    return False, None


def tag(rid):
    return "s2bhs-" + rid


def run_state(rid):
    D = AR + "/calls/" + tag(rid)
    if os.path.exists(D + ".call.json"):
        return "ended"
    if os.path.exists(D + ".call.started"):
        return "running"
    if os.path.exists(AR + "/runs/%s/plan.json" % rid):
        return "built"
    return "none"


def build_ready(write, only=None):
    ready = []
    for rid, d, T, c in all_specs():
        if only and not rid.startswith(only):
            continue
        rh, cap = spec_extra(rid)
        text, plan = derive(d, T, c, rh, cap)
        st = run_state(rid)
        dd = Path(AR, "runs", rid)
        if st == "none":
            if write:
                dd.mkdir(parents=True, exist_ok=False)
                (dd / "script.tcl").write_text(text)
                plan.update({"id": rid, "tag": tag(rid), "script": str(dd / "script.tcl"), "script_sha256": shs(text),
                             "engine_jobs": ENGINE_JOBS, "civ_tcl_sha256": CIV_TCL_SHA, "worktree": WT,
                             "worktree_head": HEAD, "load_tcl_sha256": sha(plan["load_tcl"]),
                             "tool_sha256": sha(__file__), "label": "a8s2-bhs-" + tag(rid),
                             "helpers_json_sha256": sha(os.path.join(HERE, "rehearsal-helpers.json" if rh
                                                                     else "helpers.json")),
                             "ar_tool_sha256": AR_TOOL_SHA, "width_readback": True})
                (dd / "plan.json").write_text(json.dumps(plan, indent=1, sort_keys=True) + "\n")
            st = "built"
        elif st == "built":
            if (dd / "script.tcl").read_text() != text:
                raise SystemExit("%s: built script differs from re-derivation" % rid)
        if st == "built":
            ready.append(rid)
    print(json.dumps({"ready": ready}))


def iso_epoch(s):
    s = s.replace("+00:00", "")
    main, _, frac = s.partition(".")
    return calendar.timegm(time.strptime(main, "%Y-%m-%dT%H:%M:%S")) + (float("0." + frac) if frac else 0.0)


def one(rid):
    pp = Path(AR, "runs", rid, "plan.json")
    r = {"id": rid, "state": run_state(rid), "valid": None, "notes": []}
    if not pp.is_file():
        return r
    plan = json.load(open(pp))
    r.update({k: plan.get(k) for k in ("draw", "cutoff", "case", "pool", "pool_size", "pool_t_cert",
                                       "dropped_duplicates", "final_budget_s")})
    D, t = AR + "/calls", plan["tag"]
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
    if man.get("engine_jobs") != ENGINE_JOBS or call.get("engine_jobs") != ENGINE_JOBS:
        n.append("engine_jobs %s / call %s" % (man.get("engine_jobs"), call.get("engine_jobs")))
    if man.get("label") != plan.get("label"):
        n.append("runner label %s, plan %s" % (man.get("label"), plan.get("label")))
    con = (rd / "console.log").read_text(errors="replace") if (rd / "console.log").is_file() else ""
    vals = re.findall(r"^\s*proofgrid_max_jobs\s*=\s*(\S+)", con, re.M)
    if not vals or any(v != "8" for v in vals):
        n.append("console proofgrid_max_jobs %s" % sorted(set(vals)))
    rb = width_readback(rd, man)
    r["width_readback"] = rb
    want = {"requested": "8", "max_jobs": "8", "max_local_jobs": "8"}
    if rb is None or rb.get("start") != want or rb.get("end") != want:
        n.append("native width readback %s" % rb)
    srcs = json.loads((rd / "sources.json").read_text())
    if [v for k, v in srcs.items() if k.endswith("/support/civ.tcl")] != [CIV_TCL_SHA]:
        n.append("civ.tcl sha256 differs")
    ev = jl(rd / "events.jsonl")
    # session start = run directory creation + gate queue (the moment the slot is held, just before jg starts)
    start = iso_epoch(man["created_utc"]) + float(man.get("queue_seconds") or 0.0)
    marks = {e.get("mark"): float(e["epoch_ms"]) / 1000.0 for e in ev if e.get("event") == "cf_mark" and "index" not in e}
    r["queue_s"] = round(float(man.get("queue_seconds") or 0.0), 2)
    r["startup_s"] = round(marks["script_start"] - start, 2) if "script_start" in marks else None
    hs = [e for e in ev if e.get("event") == "cf_mark" and e.get("mark") == "helper_end"]
    r["helpers"] = [{"index": int(e["index"]), "source": e["source"], "status": e["status"]} for e in hs]
    hstart = {int(e["index"]): float(e["epoch_ms"]) for e in ev if e.get("event") == "cf_mark"
              and e.get("mark") == "helper_start"}
    for h, e in zip(r["helpers"], hs):
        h["s"] = round((float(e["epoch_ms"]) - hstart.get(h["index"], float(e["epoch_ms"]))) / 1000.0, 2)
    r["accepted"] = [h["source"] for h in r["helpers"] if h["status"] == "proven"]
    r["dropped"] = [(h["source"], h["status"]) for h in r["helpers"] if h["status"] != "proven"]
    if [h["index"] for h in r["helpers"]] != list(range(1, plan["pool_size"] + 1)):
        n.append("helper events do not cover the pool in order")
    ro = [e for e in ev if e.get("event") == "cti_rosters"]
    names = [a.split("::")[-1] for a in (ro[-1]["assumes"].split() if ro else [])]
    civ = sorted(x for x in names if x.startswith("civ_"))
    want = sorted("civ_ar_a%d" % h["index"] for h in r["helpers"] if h["status"] == "proven")
    if not ro or civ != want or len(names) - len(civ) != ENV_ASSUMES:
        n.append("final assume roster differs from accepted helpers + 5 environment assumptions")
    pol = [e for e in ev if e.get("event") == "proof_policy"]
    r["final_limit"] = pol[-1].get("prove_time_limit") if pol else None
    if not pol:
        n.append("no proof_policy")
    if "prove_start" in marks:
        r["pool_phase_s"] = round(marks["prove_start"] - start, 2)
    r["status"] = {PROPS[q]: e.get("status") for e in ev if e.get("event") == "property"
                   for q in PROPS if q in str(e.get("property", ""))}
    r["jasper_time"] = {PROPS[q]: e.get("time") for e in ev if e.get("event") == "property"
                        for q in PROPS if q in str(e.get("property", ""))}
    if sorted(r["status"]) != ["PC", "RD"]:
        n.append("no property events for both originals")
    det = {}
    for e in ev:
        if e.get("event") == "cf_determined":
            for q in PROPS:
                if q in str(e.get("property", "")) and PROPS[q] not in det:
                    det[PROPS[q]] = {"status": e.get("status"), "session_s": round(float(e["epoch_ms"]) / 1000.0 - start, 2)}
    r["determined"] = det
    # watcher cross-check: verdict line seen (epoch) - session start
    wp = "%s/%s.watch.jsonl" % (D, t)
    wx = {}
    for row in jl(wp):
        m = row.get("event") == "log" and V.search(row.get("line", ""))
        if m and PROPS[m.group(2)] not in wx:
            wx[PROPS[m.group(2)]] = round(row["t"] - start, 2)
    r["watch_session_s"] = wx
    r["result"] = {}
    for k in ("RD", "PC"):
        if r["status"].get(k) == "proven" and det.get(k, {}).get("status") == "proven":
            r["result"][k] = {"proved": True, "session_s": det[k]["session_s"]}
        elif r["status"].get(k) == "proven":
            n.append("%s proven but no determination stamp" % k)
            r["result"][k] = {"proved": True, "session_s": None}
        else:
            r["result"][k] = {"proved": False, "status": r["status"].get(k)}
    r["valid"] = not n
    return r


def width_readback(rd, manifest):
    """s2_at_server.readback(), the same reading: {'start': {...}, 'end': {...}} or None if none is declared."""
    name = manifest.get("width_readback")
    if not name:
        return None
    out = {}
    try:
        lines = Path(rd, name).read_text(errors="replace").splitlines()
    except OSError:
        lines = []
    for line in lines:
        kv = dict(x.split("=", 1) for x in line.split() if "=" in x)
        if kv.get("at") in ("start", "end"):
            out[kv["at"]] = {"requested": kv.get("requested"), "max_jobs": kv.get("max_jobs"),
                             "max_local_jobs": kv.get("max_local_jobs")}
    return out


def verify_old():
    """Stage AW's stored BH-S scripts (draws 16, 17; T 450, 600), re-derived here from Stage AW's own helpers.json
    (read only): the session type is unchanged if every stored script is reproduced byte for byte."""
    global HERE, DRAWS
    old_here, old_draws = HERE, DRAWS
    HERE, DRAWS = A + "/stage-aw/bhs/tools", [16, 17]
    out = {"same": [], "differs": [], "missing": []}
    try:
        for T in (450, 600):
            for d in (16, 17):
                for c in CASES9:
                    rid = "S-d%d-T%d-%s" % (d, T, c)
                    p = os.path.join(A, "stage-aw", "bhs", "runs", rid, "script.tcl")
                    if not os.path.isfile(p):
                        out["missing"].append(rid)
                        continue
                    with open(p) as f:
                        (out["same"] if derive(d, T, c)[0] == f.read() else out["differs"]).append(rid)
    finally:
        HERE, DRAWS = old_here, old_draws
    out["ok"] = not out["differs"] and len(out["same"]) > 0
    print(json.dumps(out))


def pools_doc():
    return {"d%d-T%d" % (d, T): {"pool": ["%s/%s@%.1f" % (h["case"], h["candidate_id"], h["t_cert"])
                                          for h in pool(d, T)[0]],
                                 "dropped": pool(d, T)[1]} for T in CUTOFFS for d in DRAWS
            if any(h["draw"] == d for h in helpers())}


def verify_ar():
    """Stage AR's stored scripts, re-derived from this helpers.json: must be byte-identical (read only on stage-ar)."""
    out = {"same": [], "differs": [], "missing": []}
    for T in (300, 600):
        for d in (1, 2, 5):
            for c in CASES9:
                rid = "P-d%d-T%d-%s" % (d, T, c)
                p = Path(AR_STORED, "runs", rid, "script.tcl")
                if not p.is_file():
                    out["missing"].append(rid)
                    continue
                (out["same"] if derive(d, T, c)[0] == p.read_text() else out["differs"]).append(rid)
    out["ok"] = not out["differs"] and not out["missing"] and len(out["same"]) == 54
    print(json.dumps(out))


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    only = sys.argv[2] if len(sys.argv) > 2 else None
    if cmd == "ready":
        build_ready(True, only)
    elif cmd == "plan":
        build_ready(False, only)
    elif cmd == "pools":
        print(json.dumps(pools_doc(), indent=1, sort_keys=True))
    elif cmd == "collect":
        print(json.dumps({"stage": "A8-S2-BHS", "tool_sha256": sha(__file__),
                          "runs": [one(s[0]) for s in all_specs()]}, indent=1, sort_keys=True))
    elif cmd == "verify-old":
        verify_old()
    elif cmd == "status":
        print(json.dumps({s[0]: run_state(s[0]) for s in all_specs()}))
    else:
        sys.exit(__doc__)
