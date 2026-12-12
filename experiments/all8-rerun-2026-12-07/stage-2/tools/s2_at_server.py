"""All-8 rerun stage 2, server side: a copy of Stage AT2's at_server.py (sha256 in pins.json; the original is never
imported or edited). Changes: paths (artifacts/all8-rerun-20261207/stage-2, refused elsewhere); every runner call goes
through s2_runner.py (civ.runner.run at 8 engine jobs with the native width readback); run_facts() reads the readback
and recert / final require it at 8 (start and end). The rest is Stage AT2's text, unchanged.

Stage AT server-side tool (Python 3.9, no third-party imports). No model call. Nothing happens at import.

Two Jasper sessions of a Stage AT cell that are not serv_global stages, both through civ.runner (shared gate) of the
pinned worktree at 8 engine jobs, both on the cell's own prepared job (full design, no cut):

  recert  Stage AR's pool phase exactly (stage-ar/tools/ar_server.py derive(), without its final): for each pool
          helper P(d, 600) in the stored order, assert, limit 60 s, civ::prove, and assume it (civ_ar_a<i>) if proven.
          Writes <cell>/recert/{script.tcl,plan.json,result.json} and <cell>/seeds.json (the accepted helpers, in
          order: the `serv_global init --seed-helpers` file).
  final   RD and PC with the seed helpers (civ_gh_seed_<i>) and every certified helper of the cell (civ_gh_cert_<i>,
          each re-derived by serv_global.verify_certificate from its run, never trusted) assumed; limit
          floor(remaining - reserve - seconds since this tool started), at least 1 s; per-target determination stamps
          (cf_determined, epoch ms). Writes <cell>/final/{script.tcl,plan.json,result.json}.

  cd <worktree> && source <FP>/cadencerc && PYTHONPATH=.:src python3 -B at_server.py recert --cell-dir D --draw d
  ... at_server.py final --cell-dir D --remaining R [--reserve 25] --cert RUN_DIR:CANDIDATE ...
  ... at_server.py pools                  # the three pools (JSON), no Jasper
  ... at_server.py check-pools            # pools equal stage-ar/pools.json (by source and order), no Jasper
Every printed result is one JSON document on stdout (last line).
"""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

try:
    FP = os.environ.get("CIV_SITE_ROOT") or open(os.path.expanduser("~/.civ_site_root")).read().strip()
except OSError:
    FP = ""
if not FP.startswith("/"):
    raise SystemExit("set CIV_SITE_ROOT (or ~/.civ_site_root) to the absolute project root on the hosts")
A = FP + "/artifacts/all8-rerun-20261207/stage-2"
HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS_DIR = HERE            # fixed: s2_server.recert re-points HERE to the cell's pool directory (AT2's way)
CASES9 = ["add", "xori", "srai", "jalr", "sw", "bge", "andi", "sb", "slt"]
T_POOL = 600
HELPER_LIMIT = 60
ENGINE_JOBS = 8
ENV_ASSUMES = 5
PROPS = {"o_rd_wdata_match": "RD", "o_pc_wdata_match": "PC"}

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


def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def shs(s):
    return hashlib.sha256(s.encode() if isinstance(s, str) else s).hexdigest()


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


def helpers():
    return json.load(open(os.path.join(HERE, "helpers.json")))["helpers"]


def pool(d, T=T_POOL):
    """Stage AR's P(d, T) exactly: certified at t_cert <= T in any of the nine cells of draw d, case order then stored
    order, exact duplicate expressions dropped (first kept)."""
    hs = [h for h in helpers() if h["draw"] == d and h["t_cert"] <= T]
    hs.sort(key=lambda h: (CASES9.index(h["case"]), h["n"]))
    seen, out, dup = {}, [], []
    for h in hs:
        if h["expression"] in seen:
            dup.append({"helper": "%s/%s" % (h["case"], h["candidate_id"]), "same_as": seen[h["expression"]]})
            continue
        seen[h["expression"]] = "%s/%s" % (h["case"], h["candidate_id"])
        out.append(h)
    return out, dup


def pools_doc():
    return {"d%d-T600" % d: {"pool": ["%s/%s@%.1f" % (h["case"], h["candidate_id"], h["t_cert"]) for h in pool(d)[0]],
                             "dropped": pool(d)[1]} for d in (1, 2, 5)}


def sg():
    from civ import serv_global  # the pinned worktree's module (PYTHONPATH=.:src)
    return serv_global


def header(job):
    """The connected context (prepared load, serv.init, rosters, no-cut check, h_rosters), as serv_global renders it."""
    return [l + "\n" for l in sg().connected_context(Path(job))]


def guard(path):
    """Refuse a write outside the stage-2 server area."""
    p = os.path.normpath(os.path.abspath(str(path)))
    if not p.startswith(A + "/"):
        raise SystemExit("refused: %s is outside %s" % (p, A))
    return path


def runner_cmd(script, label, watchdog):
    """s2_runner.py: civ.runner.run() of the worktree at 8 engine jobs with width_readback=True."""
    return [sys.executable, "-B", os.path.join(TOOLS_DIR, "s2_runner.py"), "--script", str(script), "--label", label,
            "--jobs", str(ENGINE_JOBS), "--timeout", str(int(watchdog)), "--workspace-root", FP]


def readback(rd, manifest):
    """{'start': {...}, 'end': {...}} from the run's width-readback file, or None if the run declares none."""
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


def readback_ok(rb, need_end=True):
    want = {"requested": str(ENGINE_JOBS), "max_jobs": str(ENGINE_JOBS), "max_local_jobs": str(ENGINE_JOBS)}
    if rb is None or rb.get("start") != want:
        return False
    return rb.get("end") == want or (not need_end and "end" not in rb)


def run_runner(script, label, watchdog):
    """s2_runner.py (civ.runner.run, shared gate) at 8 engine jobs with readback; (result or None, rc, stderr, cmd)."""
    cmd = runner_cmd(script, label, watchdog)
    proc = subprocess.run(cmd, capture_output=True, cwd=os.getcwd(), env=dict(os.environ, PYTHONPATH=".:src"))
    res = None
    try:
        res = json.loads(proc.stdout.decode(errors="replace").strip().splitlines()[-1])
    except (ValueError, IndexError):
        pass
    return res, proc.returncode, proc.stderr.decode(errors="replace")[-2000:], cmd


def run_facts(res):
    """Manifest, console and source facts of one runner result (validity inputs)."""
    rd = Path(res["run_dir"])
    man = json.loads((rd / "manifest.json").read_text())
    con = (rd / "console.log").read_text(errors="replace") if (rd / "console.log").is_file() else ""
    srcs = json.loads((rd / "sources.json").read_text()) if (rd / "sources.json").is_file() else {}
    return {"run_dir": str(rd), "run_id": man.get("run_id"), "created_utc": man.get("created_utc"),
            "queue_seconds": man.get("queue_seconds"), "engine_jobs": man.get("engine_jobs"),
            "script_sha256": man.get("script_sha256"), "watchdog_seconds": man.get("watchdog_seconds"),
            "console_proofgrid_max_jobs": sorted(set(re.findall(r"^\s*proofgrid_max_jobs\s*=\s*(\S+)", con, re.M))),
            "width_readback": readback(rd, man),
            "civ_tcl_sha256": [v for k, v in srcs.items() if k.endswith("/support/civ.tcl")],
            "outcome": res.get("outcome"), "returncode": res.get("returncode")}, rd


def roster_of(ev):
    ro = [e for e in ev if e.get("event") == "cti_rosters"]
    return [a.split("::")[-1] for a in (ro[-1]["assumes"].split() if ro else [])]


def write_new(path, text):
    path = Path(path)
    if path.exists():
        raise SystemExit("%s exists; a stage runs once" % path)
    path.write_text(text)


# --- recert ---------------------------------------------------------------------------------------------------

def recert_script(job, d):
    p, dup = pool(d)
    body = [CF, "set civ_ar_t0 [civ_cf_now]\n",
            "civ::emit [dict create event cf_mark mark script_start epoch_ms $civ_ar_t0]\n"] + header(job)
    body.append("civ::emit [dict create event ar_pool draw %d cutoff %d target bge size %d]\n" % (d, T_POOL, len(p)))
    for i, h in enumerate(p, 1):
        e = "{%s}" % h["expression"]
        src = "%s/%s" % (h["case"], h["candidate_id"])
        body += ["assert -name civ_ar_h%d %s\n" % (i, e),
                 "set_prove_time_limit %ds\n" % HELPER_LIMIT,
                 "civ_cf_mark helper_start index %d source %s\n" % (i, src),
                 "civ::prove civ_ar_h%d pool_helper\n" % i,
                 "set civ_ar_s [get_property_info -list status civ_ar_h%d]\n" % i,
                 "civ_cf_mark helper_end index %d source %s status $civ_ar_s\n" % (i, src),
                 "if {$civ_ar_s eq {proven}} {assume -name civ_ar_a%d %s}\n" % (i, e)]
    body += ["civ::emit [dict create event cti_rosters asserts [get_property_list -include {type assert}] assumes "
             "[get_property_list -include {type assume}]]\n",
             "civ_cf_mark recert_end\n"]
    text = "".join(body)
    if re.search(r"^\s*stopat ", text, re.M):
        raise SystemExit("stopat in script")
    return text, p, dup


def recert(cell_dir, d, label):
    t_start = time.time()
    D = Path(guard(cell_dir))
    job = D / "job"
    out = D / "recert"
    out.mkdir(exist_ok=False)
    text, p, dup = recert_script(job, d)
    write_new(out / "script.tcl", text)
    plan = {"kind": "recert", "draw": d, "cutoff": T_POOL, "pool": ["%s/%s" % (h["case"], h["candidate_id"]) for h in p],
            "pool_size": len(p), "dropped_duplicates": dup, "helper_limit_s": HELPER_LIMIT, "engine_jobs": ENGINE_JOBS,
            "script_sha256": shs(text), "job": str(job), "tool_sha256": sha(__file__),
            "helpers_json_sha256": sha(os.path.join(HERE, "helpers.json")), "tool_start_epoch": t_start}
    write_new(out / "plan.json", json.dumps(plan, indent=1, sort_keys=True) + "\n")
    res, rc, err, cmd = run_runner(out / "script.tcl", label, HELPER_LIMIT * len(p) + 240)
    result = {"stage": "recert", "plan": plan, "runner_rc": rc, "runner_stderr_tail": err, "command": cmd,
              "tool_start_epoch": t_start, "tool_end_epoch": None, "problems": []}
    n = result["problems"]
    if not res or not res.get("run_dir"):
        n.append("no runner result")
    else:
        facts, rd = run_facts(res)
        result["run"] = facts
        if facts["outcome"] != "completed" or facts["returncode"] != 0 or rc != 0:
            n.append("runner outcome %s rc %s/%s" % (facts["outcome"], facts["returncode"], rc))
        if facts["script_sha256"] != plan["script_sha256"]:
            n.append("manifest script sha256 differs from plan")
        if facts["engine_jobs"] != ENGINE_JOBS or facts["console_proofgrid_max_jobs"] != [str(ENGINE_JOBS)]:
            n.append("engine width %s / console %s" % (facts["engine_jobs"], facts["console_proofgrid_max_jobs"]))
        if not readback_ok(facts["width_readback"]):
            n.append("native width readback %s" % facts["width_readback"])
        ev = jl(rd / "events.jsonl")
        marks = {e.get("mark"): float(e["epoch_ms"]) / 1000.0 for e in ev if e.get("event") == "cf_mark"
                 and "index" not in e}
        hs = [e for e in ev if e.get("event") == "cf_mark" and e.get("mark") == "helper_end"]
        hst = {int(e["index"]): float(e["epoch_ms"]) for e in ev if e.get("event") == "cf_mark"
               and e.get("mark") == "helper_start"}
        rows = []
        for e in hs:
            i = int(e["index"])
            rows.append({"index": i, "source": e["source"], "status": e["status"],
                         "s": round((float(e["epoch_ms"]) - hst.get(i, float(e["epoch_ms"]))) / 1000.0, 2)})
        result["helpers"] = rows
        if [r["index"] for r in rows] != list(range(1, len(p) + 1)) or \
                [r["source"] for r in rows] != plan["pool"]:
            n.append("helper events do not cover the pool in order")
        accepted = [r["index"] for r in rows if r["status"] == "proven"]
        names = roster_of(ev)
        civ = sorted(x for x in names if x.startswith("civ_"))
        if civ != sorted("civ_ar_a%d" % i for i in accepted) or len(names) - len(civ) != ENV_ASSUMES:
            n.append("assume roster differs from accepted helpers + 5 environment assumptions")
        result["marks_epoch"] = marks
        result["accepted"] = [plan["pool"][i - 1] for i in accepted]
        result["dropped"] = [(r["source"], r["status"]) for r in rows if r["status"] != "proven"]
        seeds = {"helpers": [{"expression": p[i - 1]["expression"], "source": plan["pool"][i - 1]} for i in accepted],
                 "recertification": {"run_dir": facts["run_dir"], "run_id": facts["run_id"],
                                     "script_sha256": facts["script_sha256"], "draw": d, "cutoff": T_POOL,
                                     "accepted": len(accepted), "offered": len(p)}}
        if not n and accepted:
            write_new(D / "seeds.json", json.dumps(seeds, indent=1, sort_keys=True) + "\n")
            result["seeds_file"] = str(D / "seeds.json")
            result["seeds_sha256"] = sha(D / "seeds.json")
    result["tool_end_epoch"] = time.time()
    result["valid"] = not n
    write_new(out / "result.json", json.dumps(result, indent=1, sort_keys=True) + "\n")
    return result


# --- final ----------------------------------------------------------------------------------------------------

def final(cell_dir, remaining, reserve, certs, label):
    t_start = time.time()
    g = sg()
    D = Path(guard(cell_dir))
    job = D / "job"
    out = D / "final"
    out.mkdir(exist_ok=False)
    seed_doc = json.loads((D / "seeds.json").read_text()) if (D / "seeds.json").is_file() else {"helpers": []}
    seeds = [x["expression"] for x in seed_doc["helpers"]]
    learned = []
    for spec in certs:   # RUN_DIR:CANDIDATE, re-derived from the run's own artifacts (never trusted)
        run_dir, cid = spec.rsplit(":", 1)
        rv = g.revalidate_helper(job, FP, run_dir, cid)
        if (rv["direct"] or {}).get("verdict") != "proved_global":
            raise SystemExit("%s has no direct global proof" % spec)
        flow = g.flow_record(run_dir)
        if (flow.get(g.SEED_KEY) or {}).get("sha256") != (sha(D / "seeds.json") if seeds else None):
            raise SystemExit("%s was not run under this cell's seed file" % spec)
        cert = g.certificate("direct_global", str(Path(run_dir).resolve()), cid, rv["helper_key"])
        identity = g.verify_certificate(job, FP, cert)
        learned.append({"spec": spec, "candidate_id": cid, "expression": identity["expression"],
                        "helper_key": rv["helper_key"]})
    if len({x["expression"] for x in learned}) != len(learned):
        raise SystemExit("a certified expression appears twice")
    body = [CF, "set civ_at_t0 [civ_cf_now]\n",
            "civ::emit [dict create event cf_mark mark script_start epoch_ms $civ_at_t0]\n"] + header(job)
    body += ["assume -name civ_gh_seed_%d {%s}\n" % (i, e) for i, e in enumerate(seeds, 1)]
    body += ["assume -name civ_gh_cert_%d {%s}\n" % (i, x["expression"]) for i, x in enumerate(learned, 1)]
    body += ["civ::emit [dict create event cti_rosters asserts [get_property_list -include {type assert}] assumes "
             "[get_property_list -include {type assume}]]\n",
             # limit = remaining - reserve - seconds since this tool started (tool start epoch passed in), >= 1
             "set civ_at_used [expr {([civ_cf_now] - %d) / 1000.0}]\n" % int(t_start * 1000),
             "set civ_at_lim [expr {int(floor(%.3f - $civ_at_used))}]\n" % (remaining - reserve),
             "if {$civ_at_lim < 1} {set civ_at_lim 1}\n",
             "set_prove_time_limit ${civ_at_lim}s\n",
             "civ::emit [dict create event proof_policy purpose at_final prove_time_limit [get_prove_time_limit] "
             "engine_mode [get_engine_mode] used_s $civ_at_used]\n",
             "civ_cf_mark prove_start\n",
             "set civ_reason [prove -property $original_targets -on_determined civ_cf_determined]\n",
             "civ_cf_mark prove_end result $civ_reason\n",
             "foreach civ_t $original_targets {civ::record $civ_t connected $civ_reason}\n",
             "report -json -file helper-native.json\n"]
    text = "".join(body)
    if re.search(r"^\s*stopat ", text, re.M):
        raise SystemExit("stopat in script")
    write_new(out / "script.tcl", text)
    plan = {"kind": "final", "remaining_s": remaining, "reserve_s": reserve, "seeds": len(seeds),
            "seeds_sha256": sha(D / "seeds.json") if seeds else None, "learned": learned,
            "script_sha256": shs(text), "job": str(job), "tool_sha256": sha(__file__), "tool_start_epoch": t_start,
            "engine_jobs": ENGINE_JOBS}
    write_new(out / "plan.json", json.dumps(plan, indent=1, sort_keys=True) + "\n")
    res, rc, err, cmd = run_runner(out / "script.tcl", label, max(remaining, 60) + 240)
    result = {"stage": "final", "plan": plan, "runner_rc": rc, "runner_stderr_tail": err, "command": cmd,
              "tool_start_epoch": t_start, "problems": []}
    n = result["problems"]
    if not res or not res.get("run_dir"):
        n.append("no runner result")
    else:
        facts, rd = run_facts(res)
        result["run"] = facts
        if facts["outcome"] != "completed" or facts["returncode"] != 0 or rc != 0:
            n.append("runner outcome %s rc %s/%s" % (facts["outcome"], facts["returncode"], rc))
        if facts["script_sha256"] != plan["script_sha256"]:
            n.append("manifest script sha256 differs from plan")
        if facts["engine_jobs"] != ENGINE_JOBS or facts["console_proofgrid_max_jobs"] != [str(ENGINE_JOBS)]:
            n.append("engine width %s / console %s" % (facts["engine_jobs"], facts["console_proofgrid_max_jobs"]))
        if not readback_ok(facts["width_readback"]):
            n.append("native width readback %s" % facts["width_readback"])
        ev = jl(rd / "events.jsonl")
        names = roster_of(ev)
        want = sorted(["civ_gh_seed_%d" % i for i in range(1, len(seeds) + 1)] +
                      ["civ_gh_cert_%d" % i for i in range(1, len(learned) + 1)])
        civ = sorted(x for x in names if x.startswith("civ_"))
        if civ != want or len(names) - len(civ) != ENV_ASSUMES:
            n.append("final assume roster differs from seeds + certified + 5 environment assumptions")
        pol = [e for e in ev if e.get("event") == "proof_policy"]
        result["prove_time_limit"] = pol[-1].get("prove_time_limit") if pol else None
        marks = {e.get("mark"): float(e["epoch_ms"]) / 1000.0 for e in ev if e.get("event") == "cf_mark"}
        result["marks_epoch"] = marks
        status = {PROPS[q]: e.get("status") for e in ev if e.get("event") == "property"
                  for q in PROPS if q in str(e.get("property", ""))}
        result["status"] = status
        result["jasper_time"] = {PROPS[q]: e.get("time") for e in ev if e.get("event") == "property"
                                 for q in PROPS if q in str(e.get("property", ""))}
        det = {}
        for e in ev:
            if e.get("event") == "cf_determined":
                for q in PROPS:
                    if q in str(e.get("property", "")) and PROPS[q] not in det:
                        det[PROPS[q]] = {"status": e.get("status"), "epoch": float(e["epoch_ms"]) / 1000.0,
                                         "since_tool_start_s": round(float(e["epoch_ms"]) / 1000.0 - t_start, 3)}
        result["determined"] = det
        if sorted(status) != ["PC", "RD"]:
            n.append("no property events for both originals")
        for k in ("RD", "PC"):
            if status.get(k) == "proven" and (det.get(k) or {}).get("status") != "proven":
                n.append("%s proven but no determination stamp" % k)
    result["tool_end_epoch"] = time.time()
    result["valid"] = not n
    write_new(out / "result.json", json.dumps(result, indent=1, sort_keys=True) + "\n")
    return result


def check_pools():
    ar = json.load(open(os.path.join(HERE, "ar-pools.json")))
    mine = pools_doc()
    return {k: {"equal": ar[k]["pool"] == mine[k]["pool"] and ar[k]["dropped"] == mine[k]["dropped"],
                "size": len(mine[k]["pool"])} for k in mine}


def main(argv):
    if not argv:
        raise SystemExit(__doc__)
    cmd, args = argv[0], argv[1:]

    def opt(name, default=None, many=False):
        vals = [args[i + 1] for i, a in enumerate(args[:-1]) if a == name]
        return vals if many else (vals[-1] if vals else default)
    if cmd == "pools":
        out = pools_doc()
    elif cmd == "check-pools":
        out = check_pools()
    elif cmd == "recert":
        out = recert(opt("--cell-dir"), int(opt("--draw")), opt("--label"))
    elif cmd == "final":
        out = final(opt("--cell-dir"), float(opt("--remaining")), float(opt("--reserve", "25")),
                    opt("--cert", many=True), opt("--label"))
    else:
        raise SystemExit(__doc__)
    print(json.dumps(out, sort_keys=True, default=str))


if __name__ == "__main__":
    main(sys.argv[1:])
