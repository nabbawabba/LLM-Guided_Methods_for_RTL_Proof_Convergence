#!/usr/bin/env python3
"""Stage AQ per-cell audit (client side; zero model, zero Jasper; one read-only ssh to the cell's host).

Checks that the cell ran the registered setting, from its own records:
  inits      every `civ.serv_global init` stage of the cell (root, child, ag<n>) is in record.stage_aq.inits with
             anomaly_listing every_anomaly, and every server run directory of the cell (root, child, batch<n>) has
             `anomaly_listing: every_anomaly` in its flow.json (read over ssh);
  requests   every model turn (telemetry kind=model) has a record.stage_aq.requests row with max_candidates 4 and the
             anomaly listing, and the local request file of that turn says max_candidates 4;
  finals     every final / premise tool call went through bgcl8q.py or pscwq.py and its stderr shows the aqcap binding
             (serv_global.MAX_HELPERS 4); no call names bgcl8g.py, bgcl8u.py or pscwu.py directly;
  pin        record.stage_aq.pin and the server head equal stage-aq/tools/pin.json; lc_MAX_H 4;
  validity   the cell finished (elapsed_since_t0 present), audit_ok, no stop; model turns counted (accounting tasks).
Writes nothing; prints one JSON object; exit 0 if every check holds, 1 otherwise, 2 if the cell is absent.

  python3 -B stage-aq/tools/aq_audit.py --root bge-11
"""
import json
from pathlib import Path
import re
import shlex
import subprocess
import sys
import os

HERE = Path(__file__).resolve().parent
STAGE = HERE.parent
L = STAGE.parent
FLAG = "every_anomaly"
PIN = json.loads((HERE / "pin.json").read_text())
ENV = dict(os.environ, PATH=str(L / "stage-z" / "bin") + ":" + os.environ.get("PATH", ""))


def rj(p):
    try:
        return json.loads(Path(p).read_text())
    except (OSError, ValueError):
        return None


def turn_file(label):
    return f"{label}-request.json"


def main(argv):
    root = argv[argv.index("--root") + 1] if "--root" in argv[:-1] else None
    gd = STAGE / "tools-global" / "roots" / str(root) / "client" / "cells" / f"aq-g-{root}"
    g = rj(gd / "cell.json")
    if not g:
        print(json.dumps({"root": root, "present": False}))
        return 2
    aq = g.get("stage_aq") or {}
    out = {"root": root, "cell": g.get("cell"), "outcome": g.get("outcome"), "checks": {}}
    ck = out["checks"]
    init_labels = sorted(l for l in (g.get("stages") or {}) if l == "init" or l.endswith("-init"))
    got = {x["label"]: x.get("anomaly_listing") for x in aq.get("inits") or []}
    ck["inits"] = {"labels": init_labels, "recorded": got,
                   "ok": bool(init_labels) and all(got.get(l) == FLAG for l in init_labels)}
    tel = []
    for line in (gd / "telemetry.jsonl").read_text().splitlines() if (gd / "telemetry.jsonl").is_file() else []:
        try:
            tel.append(json.loads(line))
        except ValueError:
            pass
    turns = [e["label"] for e in tel if e.get("kind") == "model"]
    reqs = {x["label"]: x for x in aq.get("requests") or []}
    files = {t: (rj(gd / turn_file(t)) or {}).get("max_candidates") for t in turns}
    ck["requests"] = {"turns": turns, "file_max_candidates": files,
                      "ok": all(reqs.get(t, {}).get("max_candidates") == 4 and reqs.get(t, {}).get("anomaly_listing")
                                and files[t] == 4 for t in turns)}
    calls = [e for e in tel if e.get("kind") == "civ" and re.search(r"/tools/[A-Za-z0-9_]+\.py", e.get("command", ""))]
    finals = []
    for e in calls:
        tool = re.search(r"/tools/([A-Za-z0-9_]+\.py)", e["command"]).group(1)
        errs = sorted((gd / "calls").glob(f"{e.get('seq', -1):03d}-*.err"))
        err = errs[0].read_text(errors="replace") if errs else ""
        finals.append({"label": e.get("label"), "tool": tool,
                       "aqcap_bound": '"aqcap": "bound"' in err and '"serv_global.MAX_HELPERS": 4' in err})
    wrong = [f for f in finals if f["tool"] in ("bgcl8g.py", "bgcl8u.py", "pscwu.py", "bgcl8.py", "pscw.py")]
    unbound = [f for f in finals if f["tool"] in ("bgcl8q.py", "pscwq.py") and not f["aqcap_bound"]]
    ck["finals"] = {"calls": finals, "direct_frozen_entries": wrong, "unbound": unbound, "ok": not wrong and not unbound}
    sc = g.get("server_cell")
    host = (g.get("host") or "eda-3")
    prog = ("import json,glob,os,sys; c=sys.argv[1]; print(json.dumps({os.path.basename(os.path.dirname(p)): "
            "json.load(open(p)).get('anomaly_listing') for p in sorted(glob.glob(c+'/*/flow.json'))}))")
    flows = {}
    if sc:
        try:
            r = subprocess.run(["ssh", "-n", "-o", "BatchMode=yes", "-o", "ConnectTimeout=15", host,
                                "python3 -c %s %s" % (shlex.quote(prog), shlex.quote(sc))], capture_output=True,
                               text=True, timeout=120, env=ENV, stdin=subprocess.DEVNULL)
            flows = json.loads(r.stdout or "{}")
        except (subprocess.SubprocessError, ValueError, OSError) as exc:
            flows = {"error": str(exc)}
    ck["server_flows"] = {"flows": flows, "ok": bool(flows) and "error" not in flows
                          and all(v == FLAG for v in flows.values())}
    ck["pin"] = {"record": aq.get("pin"), "server_head": g.get("server_head"), "lc_MAX_H": aq.get("lc_MAX_H"),
                 "ok": aq.get("pin") == PIN and aq.get("lc_MAX_H") == 4 and
                 (g.get("server_head") in (None, PIN["commit"]) or str(g.get("server_head")).startswith(PIN["commit"][:7]))}
    tasks = sorted(p.name for p in (gd / "accounting" / "tasks").glob("*.json") if not p.name.endswith(".start.json")) \
        if (gd / "accounting" / "tasks").is_dir() else []
    ck["validity"] = {"finished": "elapsed_since_t0" in g, "audit_ok": g.get("audit_ok"), "stop": g.get("stop"),
                      "model_turns": len(turns), "accounting_tasks": len(tasks),
                      "ok": "elapsed_since_t0" in g and g.get("audit_ok") is True and not g.get("stop")}
    out["ok"] = all(v["ok"] for v in ck.values())
    print(json.dumps(out, indent=1, sort_keys=True, default=str))
    return 0 if out["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
