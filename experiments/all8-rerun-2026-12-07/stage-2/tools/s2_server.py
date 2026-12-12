"""All-8 rerun stage 2, server side (schedule C and the width audit; Python 3.9; no model call). Nothing happens at
import. A copy of Stage AW's aw_server.py (sha256 in pins.json; never imported or edited) with these changes:
  * it uses s2_at_server.py (Stage AT2's at_server.py re-pointed) and runs every runner call through s2_runner.py
    (8 engine jobs, native width readback); `final` also requires the readback at 8 (start; and end unless stopped);
  * recert / final / stop refuse a cell directory outside artifacts/all8-rerun-20261207/stage-2;
  * new verb `audit --dir D [--dir D ...]`: every native run referenced by any JSON file under D (call.json, result.json,
    seeds.json, flow.json, ...) must have manifest engine_jobs 8, console proofgrid_max_jobs 8 only, and a native
    width readback of 8 at start and end; every flow.json under D must pin consumer_jobs 8 and h_proof_jobs 8 and
    every job.json engine_jobs 8. Prints {"ok": ..., "bad": [...]} and exits 2 when not ok.
The Stage AW docstring follows (aw_server.py / at_server.py read as s2_server.py / s2_at_server.py).

Stage AW server-side tool (schedule C; Python 3.9; no model call). Nothing happens at import.

A copy of Stage AT2's at2_server.py (resolve, recert unchanged) whose `final` can run as a stoppable track:
  * the runner (civ.runner, shared gate, 8 engine jobs) is started with Popen; its pid is written to <out>/runner.pid;
  * a controller stop is `touch <out>/STOP` then SIGTERM to that pid (the runner turns SIGTERM into its own clean
    "interrupted" path: Jasper process group stopped, gate slot released, result.json written). If STOP exists before
    the runner starts, the runner is not started;
  * a stopped track is valid when STOP was requested and every property it reports proven has a determination stamp;
    the properties without a stamp are simply not determined by that track.
`peek` reads a running track without touching it: plan (tool start epoch), runner pid alive or not, the live
events.jsonl of its run (cf_determined stamps) and whether result.json exists.

  cd <worktree> && source <FP>/cadencerc && PYTHONPATH=.:src python3 -B aw_server.py recert --cell-dir D --key K \
      --case C --label L
  ... aw_server.py final --cell-dir D --out-name F --remaining R --reserve 25 --label L [--cert RUN:CID ...]
  ... aw_server.py final --cell-dir D --out-name uretry2 --fixed-limit 60 --label L --cert RUN:CID ...
  ... aw_server.py peek --cell-dir D --out-name F --label L
  ... aw_server.py stop --cell-dir D --out-name F
  ... aw_server.py resolve --pools P --helpers H --key K
"""
import glob
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
CASES9 = ["add", "xori", "srai", "jalr", "sw", "bge", "andi", "sb", "slt"]


def _at():
    if HERE not in sys.path:
        sys.path.insert(0, HERE)
    import s2_at_server
    return s2_at_server


def draw_of(key):
    m = re.fullmatch(r"d(\d+)-T(\d+)", key)
    if not m:
        raise SystemExit("pool key must be d<draw>-T<cutoff>, not %r" % key)
    return int(m.group(1)), int(m.group(2))


def resolve(pools_file, helpers_file, key):
    """The pool (helpers in stored order) of `key`; every id 'case/cid@t' must match exactly one stored helper."""
    d, _ = draw_of(key)
    pools = json.load(open(pools_file))
    hs = json.load(open(helpers_file))["helpers"]
    out = []
    for ref in pools[key]["pool"]:
        case, rest = ref.split("/", 1)
        cid, t = rest.rsplit("@", 1)
        m = [h for h in hs if h["draw"] == d and h["case"] == case and h["candidate_id"] == cid
             and abs(h["t_cert"] - float(t)) < 0.06]
        if len(m) != 1:
            raise SystemExit("pool id %s matches %d helpers" % (ref, len(m)))
        out.append(m[0])
    if len({h["expression"] for h in out}) != len(out):
        raise SystemExit("duplicate expression in pool %s" % key)
    return out, pools[key].get("dropped", [])


def recert(cell_dir, key, case, label):
    """Stage AT2's recert, unchanged."""
    at = _at()
    D = Path(at.guard(cell_dir))
    p, dup = resolve(D / "pool" / "pools.json", D / "pool" / "helpers.json", key)
    d, T = draw_of(key)
    at.pool = lambda d_, T_=None: (p, dup)
    at.T_POOL = T
    at.HERE = str(D / "pool")
    base = at.recert_script
    at.recert_script = lambda job, d_: (lambda r: (r[0].replace(" target bge size ", " target %s size " % case),
                                                   r[1], r[2]))(base(job, d_))
    return at.recert(D, d, label)


def safe_label(label):
    return re.sub(r"[^A-Za-z0-9_.-]", "_", label)[:80]


def run_runner_pid(at, script, label, watchdog, out):
    """at_server.run_runner with Popen: the runner's pid goes to <out>/runner.pid (the stop handle)."""
    cmd = at.runner_cmd(script, label, watchdog)
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=os.getcwd(),
                            env=dict(os.environ, PYTHONPATH=".:src"))
    (out / "runner.pid").write_text("%d\n" % proc.pid)
    if (out / "STOP").exists():                              # a stop that arrived while the pid was being written
        try:
            os.kill(proc.pid, signal.SIGTERM)
        except OSError:
            pass
    so, se = proc.communicate()
    res = None
    try:
        res = json.loads(so.decode(errors="replace").strip().splitlines()[-1])
    except (ValueError, IndexError):
        pass
    return res, proc.returncode, se.decode(errors="replace")[-2000:], cmd


def final(cell_dir, out_name, label, certs, fixed_limit=None, remaining=None, reserve=25.0):
    """Stage AT2's final (seeds + re-derived certificates, determination stamps), stoppable."""
    at = _at()
    t_start = time.time()
    g = at.sg()
    D = Path(at.guard(cell_dir))
    job = D / "job"
    out = D / out_name
    if out.is_dir() and (out / "STOP").exists() and not any(x.name != "STOP" for x in out.iterdir()):
        result = {"stage": out_name, "tool_start_epoch": t_start, "problems": [], "stopped": True,
                  "not_launched": True, "status": {}, "jasper_time": {}, "determined": {}, "valid": True,
                  "note": "stopped by the controller before this tool started", "tool_end_epoch": time.time()}
        at.write_new(out / "result.json", json.dumps(result, indent=1, sort_keys=True) + "\n")
        return result
    out.mkdir(exist_ok=False)
    seed_doc = json.loads((D / "seeds.json").read_text())
    seeds = [x["expression"] for x in seed_doc["helpers"]]
    learned = []
    for spec in certs:
        run_dir, cid = spec.rsplit(":", 1)
        rv = g.revalidate_helper(job, at.FP, run_dir, cid)
        if (rv["direct"] or {}).get("verdict") != "proved_global":
            raise SystemExit("%s has no direct global proof" % spec)
        flow = g.flow_record(run_dir)
        if (flow.get(g.SEED_KEY) or {}).get("sha256") != at.sha(D / "seeds.json"):
            raise SystemExit("%s was not run under this cell's seed file" % spec)
        cert = g.certificate("direct_global", str(Path(run_dir).resolve()), cid, rv["helper_key"])
        identity = g.verify_certificate(job, at.FP, cert)
        learned.append({"spec": spec, "candidate_id": cid, "expression": identity["expression"],
                        "helper_key": rv["helper_key"]})
    if len({x["expression"] for x in learned}) != len(learned):
        raise SystemExit("a certified expression appears twice")
    body = [at.CF, "set civ_at_t0 [civ_cf_now]\n",
            "civ::emit [dict create event cf_mark mark script_start epoch_ms $civ_at_t0]\n"] + at.header(job)
    body += ["assume -name civ_gh_seed_%d {%s}\n" % (i, e) for i, e in enumerate(seeds, 1)]
    body += ["assume -name civ_gh_cert_%d {%s}\n" % (i, x["expression"]) for i, x in enumerate(learned, 1)]
    body += ["civ::emit [dict create event cti_rosters asserts [get_property_list -include {type assert}] assumes "
             "[get_property_list -include {type assume}]]\n"]
    if fixed_limit is not None:
        body += ["set civ_at_used [expr {([civ_cf_now] - %d) / 1000.0}]\n" % int(t_start * 1000),
                 "set civ_at_lim %d\n" % int(fixed_limit)]
    else:
        body += ["set civ_at_used [expr {([civ_cf_now] - %d) / 1000.0}]\n" % int(t_start * 1000),
                 "set civ_at_lim [expr {int(floor(%.3f - $civ_at_used))}]\n" % (remaining - reserve),
                 "if {$civ_at_lim < 1} {set civ_at_lim 1}\n"]
    body += ["set_prove_time_limit ${civ_at_lim}s\n",
             "civ::emit [dict create event proof_policy purpose aw_%s prove_time_limit [get_prove_time_limit] "
             "engine_mode [get_engine_mode] used_s $civ_at_used]\n" % out_name,
             "civ_cf_mark prove_start\n",
             "set civ_reason [prove -property $original_targets -on_determined civ_cf_determined]\n",
             "civ_cf_mark prove_end result $civ_reason\n",
             "foreach civ_t $original_targets {civ::record $civ_t connected $civ_reason}\n",
             "report -json -file helper-native.json\n"]
    text = "".join(body)
    if re.search(r"^\s*stopat ", text, re.M):
        raise SystemExit("stopat in script")
    at.write_new(out / "script.tcl", text)
    plan = {"kind": out_name, "fixed_limit_s": fixed_limit, "remaining_s": remaining, "reserve_s": reserve,
            "seeds": len(seeds), "seeds_sha256": at.sha(D / "seeds.json"), "learned": learned,
            "script_sha256": at.shs(text), "job": str(job), "tool_sha256": at.sha(__file__),
            "at_server_sha256": at.sha(at.__file__), "tool_start_epoch": t_start, "engine_jobs": at.ENGINE_JOBS,
            "label": label, "safe_label": safe_label(label)}
    at.write_new(out / "plan.json", json.dumps(plan, indent=1, sort_keys=True) + "\n")
    result = {"stage": out_name, "plan": plan, "tool_start_epoch": t_start, "problems": [], "stopped": False}
    n = result["problems"]
    if (out / "STOP").exists():
        result.update(stopped=True, not_launched=True, status={}, jasper_time={}, determined={})
        result["tool_end_epoch"] = time.time()
        result["valid"] = True
        at.write_new(out / "result.json", json.dumps(result, indent=1, sort_keys=True) + "\n")
        return result
    budget = fixed_limit if fixed_limit is not None else max(remaining, 60)
    res, rc, err, cmd = run_runner_pid(at, out / "script.tcl", label, budget + 240, out)
    stop_requested = (out / "STOP").exists()
    result.update(runner_rc=rc, runner_stderr_tail=err, command=cmd)
    if not res or not res.get("run_dir"):
        n.append("no runner result")
    else:
        facts, rd = at.run_facts(res)
        result["run"] = facts
        stopped = stop_requested and facts["outcome"] == "interrupted"
        result["stopped"] = stopped
        if not stopped and (facts["outcome"] != "completed" or facts["returncode"] != 0 or rc != 0):
            n.append("runner outcome %s rc %s/%s" % (facts["outcome"], facts["returncode"], rc))
        if facts["script_sha256"] != plan["script_sha256"]:
            n.append("manifest script sha256 differs from plan")
        if facts["engine_jobs"] != at.ENGINE_JOBS or (facts["console_proofgrid_max_jobs"] != [str(at.ENGINE_JOBS)]
                                                     and not (stopped and not facts["console_proofgrid_max_jobs"])):
            n.append("engine width %s / console %s" % (facts["engine_jobs"], facts["console_proofgrid_max_jobs"]))
        if not at.readback_ok(facts["width_readback"], need_end=not stopped):
            n.append("native width readback %s" % facts["width_readback"])
        ev = at.jl(rd / "events.jsonl")
        names = at.roster_of(ev)
        want = sorted(["civ_gh_seed_%d" % i for i in range(1, len(seeds) + 1)] +
                      ["civ_gh_cert_%d" % i for i in range(1, len(learned) + 1)])
        civ = sorted(x for x in names if x.startswith("civ_"))
        if names or not stopped:
            if civ != want or len(names) - len(civ) != at.ENV_ASSUMES:
                n.append("assume roster differs from seeds + certified + 5 environment assumptions")
        pol = [e for e in ev if e.get("event") == "proof_policy"]
        result["prove_time_limit"] = pol[-1].get("prove_time_limit") if pol else None
        if fixed_limit is not None and pol and \
                result["prove_time_limit"] not in ("%ds" % int(fixed_limit), str(int(fixed_limit))):
            n.append("prove limit %s, not the fixed %s s" % (result["prove_time_limit"], fixed_limit))
        result["marks_epoch"] = {e.get("mark"): float(e["epoch_ms"]) / 1000.0 for e in ev if e.get("event") == "cf_mark"}
        det = determinations(ev, t_start, at.PROPS)
        result["determined"] = det
        status = {at.PROPS[q]: e.get("status") for e in ev if e.get("event") == "property"
                  for q in at.PROPS if q in str(e.get("property", ""))}
        if stopped:                                           # no closing property events: the stamps decide
            for k, v in det.items():
                status.setdefault(k, v.get("status"))
        result["status"] = status
        result["jasper_time"] = {at.PROPS[q]: e.get("time") for e in ev if e.get("event") == "property"
                                 for q in at.PROPS if q in str(e.get("property", ""))}
        if not stopped and sorted(status) != ["PC", "RD"]:
            n.append("no property events for both originals")
        for k in ("RD", "PC"):
            if status.get(k) == "proven" and (det.get(k) or {}).get("status") != "proven":
                n.append("%s proven but no determination stamp" % k)
    result["tool_end_epoch"] = time.time()
    result["valid"] = not n
    at.write_new(out / "result.json", json.dumps(result, indent=1, sort_keys=True) + "\n")
    return result


def determinations(ev, t_start, props):
    det = {}
    for e in ev:
        if e.get("event") == "cf_determined":
            for q in props:
                if q in str(e.get("property", "")) and props[q] not in det:
                    det[props[q]] = {"status": e.get("status"), "epoch": float(e["epoch_ms"]) / 1000.0,
                                     "since_tool_start_s": round(float(e["epoch_ms"]) / 1000.0 - t_start, 3)}
    return det


def alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except (OSError, TypeError):
        return False


def peek(cell_dir, out_name, label):
    """A running (or ended) track, read only: no Jasper, nothing written."""
    at = _at()
    out = Path(cell_dir) / out_name
    doc = {"out": str(out), "exists": out.is_dir(), "plan": False, "runner_pid": None, "alive": None,
           "run_dir": None, "determined": {}, "result": (out / "result.json").is_file(), "stop": (out / "STOP").exists()}
    if not out.is_dir():
        return doc
    if (out / "plan.json").is_file():
        plan = json.loads((out / "plan.json").read_text())
        doc["plan"], doc["tool_start_epoch"] = True, plan["tool_start_epoch"]
        runs = sorted(glob.glob("%s/artifacts/runs/*-%s-*" % (at.FP, plan.get("safe_label") or safe_label(label))))
        runs = [r for r in runs if os.path.basename(r)[17:].rsplit("-", 1)[0] == (plan.get("safe_label")
                                                                                   or safe_label(label))]
        if runs:
            doc["run_dir"] = runs[-1]
            doc["determined"] = determinations(at.jl(Path(runs[-1]) / "events.jsonl"), plan["tool_start_epoch"],
                                               at.PROPS)
    if (out / "runner.pid").is_file():
        pid = int((out / "runner.pid").read_text().strip())
        doc["runner_pid"], doc["alive"] = pid, alive(pid)
    return doc


def stop(cell_dir, out_name):
    """touch STOP, then SIGTERM the runner if its pid is known and alive (the runner cleans up itself)."""
    out = Path(_at().guard(cell_dir)) / out_name
    if not out.is_dir():
        out.mkdir(parents=True)                              # a stop before the track's tool started: it will not run
    (out / "STOP").touch()
    doc = {"stop_file": True, "runner_pid": None, "signalled": False, "result": (out / "result.json").is_file()}
    if (out / "runner.pid").is_file():
        pid = int((out / "runner.pid").read_text().strip())
        doc["runner_pid"] = pid
        if alive(pid):
            try:
                os.kill(pid, signal.SIGTERM)
                doc["signalled"] = True
            except OSError as exc:
                doc["error"] = str(exc)
    return doc


def audit(dirs):
    """Width audit of every native run referenced under `dirs` (read only)."""
    at = _at()
    runs_root = at.FP + "/artifacts/runs/"
    refs, flows, jobs, bad, notes = {}, {}, {}, [], []

    def walk(obj, where):
        if isinstance(obj, dict):
            for k, v in obj.items():
                if k == "run_dir" and isinstance(v, str) and v.startswith(runs_root):
                    refs.setdefault(os.path.basename(v.rstrip("/")), set()).add(where)
                elif k == "run_id" and isinstance(v, str) and re.fullmatch(r"\d{8}T\d{6}Z-[A-Za-z0-9_.-]+", v):
                    refs.setdefault(v, set()).add(where)
                else:
                    walk(v, where)
        elif isinstance(obj, list):
            for v in obj:
                walk(v, where)
    for d in dirs:
        d = os.path.normpath(os.path.abspath(d))
        if not d.startswith(at.FP + "/artifacts/"):
            bad.append({"dir": d, "problem": "not under artifacts/"})
            continue
        if not os.path.isdir(d):
            bad.append({"dir": d, "problem": "no such directory"})
            continue
        for root, _, files in os.walk(d):
            for f in files:
                if not f.endswith(".json"):
                    continue
                path = os.path.join(root, f)
                try:
                    if os.path.getsize(path) > 50 * 1024 * 1024:
                        continue
                    doc = json.load(open(path))
                except (OSError, ValueError):
                    continue
                walk(doc, path)
                if f == "flow.json" and isinstance(doc, dict) and doc.get("probe") == "serv_global":
                    flows[path] = {"consumer_jobs": doc.get("consumer_jobs"), "h_proof_jobs": doc.get("h_proof_jobs")}
                if f == "job.json" and os.path.basename(root) == "job":
                    jobs[path] = doc.get("engine_jobs") if isinstance(doc, dict) else None
    for path, w in flows.items():
        if w != {"consumer_jobs": at.ENGINE_JOBS, "h_proof_jobs": at.ENGINE_JOBS}:
            bad.append({"flow": path, "problem": "flow widths %s" % w})
    for path, w in jobs.items():
        if w != at.ENGINE_JOBS:
            bad.append({"job": path, "problem": "job engine_jobs %s" % w})
    rows = []
    for rid in sorted(refs):
        rd = Path(runs_root + rid)
        row = {"run_id": rid, "referenced_by": sorted(refs[rid])[:3]}
        rows.append(row)
        try:
            man = json.loads((rd / "manifest.json").read_text())
        except (OSError, ValueError):
            row["problem"] = "no manifest"
            bad.append(row)
            continue
        con = (rd / "console.log").read_text(errors="replace") if (rd / "console.log").is_file() else ""
        cons = sorted(set(re.findall(r"^\s*proofgrid_max_jobs\s*=\s*(\S+)", con, re.M)))
        rb = at.readback(rd, man)
        launched = (rd / "console.log").is_file()
        row.update(engine_jobs=man.get("engine_jobs"), console=cons, readback=rb, launched=launched,
                   label=man.get("label"))
        p = []
        if man.get("engine_jobs") != at.ENGINE_JOBS:
            p.append("manifest engine_jobs %s" % man.get("engine_jobs"))
        if launched and cons != [str(at.ENGINE_JOBS)]:
            p.append("console proofgrid_max_jobs %s" % cons)
        if not launched:
            notes.append("%s: never launched (no console.log)" % rid)
        elif rb is None:
            p.append("no native width readback declared")
        else:
            res = {}
            try:
                res = json.loads((rd / "result.json").read_text())
            except (OSError, ValueError):
                pass
            if not at.readback_ok(rb, need_end=res.get("outcome") != "interrupted"):
                p.append("native width readback %s" % rb)
        if p:
            row["problem"] = "; ".join(p)
            bad.append(row)
    ok = not bad and bool(rows)
    if not rows:
        notes.append("no native run referenced: nothing to audit")
    return {"ok": ok, "dirs": dirs, "runs": len(rows), "flows": len(flows), "jobs": len(jobs), "bad": bad,
            "notes": notes, "engine_jobs_required": at.ENGINE_JOBS,
            "rows": [{k: r.get(k) for k in ("run_id", "label", "engine_jobs", "console", "readback", "launched")}
                     for r in rows]}


def main(argv):
    if not argv:
        raise SystemExit(__doc__)
    cmd, args = argv[0], argv[1:]

    def opt(name, default=None, many=False):
        vals = [args[i + 1] for i, a in enumerate(args[:-1]) if a == name]
        return vals if many else (vals[-1] if vals else default)
    if cmd == "resolve":
        p, dup = resolve(opt("--pools"), opt("--helpers"), opt("--key"))
        out = {"key": opt("--key"), "size": len(p), "pool": ["%s/%s@%.1f" % (h["case"], h["candidate_id"], h["t_cert"])
                                                            for h in p], "dropped": dup}
    elif cmd == "recert":
        out = recert(opt("--cell-dir"), opt("--key"), opt("--case"), opt("--label"))
    elif cmd == "final":
        fl = opt("--fixed-limit")
        out = final(opt("--cell-dir"), opt("--out-name"), opt("--label"), opt("--cert", many=True),
                    fixed_limit=None if fl is None else int(fl),
                    remaining=None if fl is not None else float(opt("--remaining")),
                    reserve=float(opt("--reserve", "25")))
    elif cmd == "peek":
        out = peek(opt("--cell-dir"), opt("--out-name"), opt("--label"))
    elif cmd == "stop":
        out = stop(opt("--cell-dir"), opt("--out-name"))
    elif cmd == "audit":
        out = audit(opt("--dir", many=True))
        print(json.dumps(out, sort_keys=True, default=str))
        sys.exit(0 if out["ok"] else 2)
    else:
        raise SystemExit(__doc__)
    print(json.dumps(out, sort_keys=True, default=str))


if __name__ == "__main__":
    main(sys.argv[1:])
