#!/usr/bin/env python3
"""Stage AE reader (client side, read only; zero Jasper, zero model).

  python3 -B stage-ae/tools/ae_show.py [CASE ...] --ssh-host eda-N              # per cell, with sources
  python3 -B stage-ae/tools/ae_show.py --summary --ssh-host eda-N               # nine rows
  python3 -B stage-ae/tools/ae_show.py ... --json
  python3 -B stage-ae/tools/ae_show.py --layout stage-u sb-1 --ssh-host eda-N   # verification on a stored draw

BH and M2 (rf_ram) come from the Stage P collector's row() itself, loaded through stage-u/su_collect.py's _collect()
(both unchanged; row's id literals re-tagged rp-g- / rp-m2c- -> ae-g- / ae-m2c-, its GT / M2C / CON -> stage-ae),
i.e. exactly the reading su_collect.py prints for Stage U:
  BH   the global cell's BH credit with a final's call-end time replaced by its per-target determination stamp
       (stage-p readcell.py: <server area>/stamps/<cell>-final-<branch>.jsonl, F + verdict line - wrapper start;
       needs --ssh-host). Without the stamp the call end is kept and marked '~' (source "call-end"). A P0 / retry
       credit is the prefix's validated-proof time (source "prefix:<stage>"), as in every collector.
  M2   the m2c audit's recomputed credit (else the m2c record, marked '?'): the earliest of prefix, learner learning
       credit + d, and the cut final's dispatch + its determination stamp seconds (time_source on_determined).
  M2-if (rf_ram_if) the earliest of the shared prefix (the same prefix source as M2: audit if present) and the third
       final's determination epoch (cf_mark prove_start epoch + cf_determined stamp seconds, Stage AD one_call /
       aa_server.cut_times) minus the global t0; credited if <= 1,800 s, the third call valid, status proven. The
       rf_ram learner's credit is not a source for M2-if.
'—' = not credited by 1,800 s (pending); 'n/a (<reason>)' = that final was not run and nothing credited it.
With --ssh-host, post-checks of the third final against the M2 final's own result.json (script sha256, helpers).
"""
import calendar
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import time

TOOLS = Path(__file__).resolve().parent
STAGE = TOOLS.parent
L = STAGE.parent
ALL = ["add", "xori", "srai", "jalr", "sw", "bge", "andi", "sb", "slt"]
TOTAL = 1800.0
sys.dont_write_bytecode = True
_spec = importlib.util.spec_from_file_location("su_collect_for_ae", L / "stage-u" / "su_collect.py")
su_collect = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(su_collect)          # read only (it builds its own Stage U row loader at import)
LAYOUTS = {   # name: (stage dir, global prefix, m2c prefix, learner prefix)
    "stage-ae": (STAGE, "ae-g", "ae-m2c", "ae-c"),
    "stage-u": (L / "stage-u", "ru-g", "ru-m2c", "ru-c"),
    "stage-p": (L / "stage-p", "rp-g", "rp-m2c", "rp-c"),
}


def collector(layout):
    d, g, m, _ = LAYOUTS[layout]
    return su_collect._collect(d / "tools-global", d / "m2c" / "cells", d / "con" / "cells", g, m)


def rj(p):
    try:
        return json.loads(Path(p).read_text())
    except (OSError, ValueError):
        return None


def epoch(utc):
    return calendar.timegm(time.strptime(utc.replace("+00:00", "Z").rstrip("Z").split(".")[0], "%Y-%m-%dT%H:%M:%S"))


def f(x):
    return "-" if x is None else ("%.1f" % x if x < 100 else "%d" % round(x))


def ssh_json(host, code, arg):
    try:
        out = subprocess.run(["ssh", "-n", "-o", "BatchMode=yes", "-o", "ConnectTimeout=15", host,
                              "python3 -I -c %s %s" % (json.dumps(code), arg)], capture_output=True, text=True,
                             timeout=120).stdout
        return json.loads(out)
    except Exception as e:
        return {"error": str(e)}


def post_checks(host, third):
    b, m2, col = third.get("build") or {}, third.get("m2") or {}, third.get("collect") or {}
    if not b.get("ok") or not m2.get("out_dir") or not col.get("plan"):
        return None
    r = ssh_json(host, "import json,sys;r=json.load(open(sys.argv[1]));print(json.dumps({'status':r.get('status'),"
                       "'sha':((r.get('parts') or {}).get('cut') or {}).get('call',{}).get('script_sha256'),"
                       "'imported':[i['assume'] for i in ((r.get('imports') or {}).get('verified') or {}).get('imported',[])]}))",
                 m2["out_dir"] + "/result.json")
    p = ssh_json(host, "import json,sys;print(json.dumps(json.load(open(sys.argv[1]))['stage_ae']))", col["plan"])
    return {"m2_status": r.get("status"), "m2_script_sha_match": r.get("sha") is not None and r.get("sha") == p.get("m2_script_sha256"),
            "helpers_match": r.get("imported") == b.get("helper_names")}


def bh_source(stage, exact):
    if stage is None:
        return None
    if str(stage).startswith(("final", "cfinal")):
        return "stamp" if exact else "call-end~"
    return "prefix:%s" % stage


def m2_source(row):
    if not row or not row.get("credited"):
        return None
    st = row.get("stage", "")
    if st.startswith("final"):
        return "stamp(%s)" % row.get("time_source")
    if st.startswith("learner"):
        return "learner"
    return st


def cell_row(c, d, host, layout="stage-ae", coll=None):
    sd, gp, mp, cp = LAYOUTS[layout]
    coll = coll or collector(layout)
    gdir = sd / "tools-global" / "roots" / f"{c}-{d}" / "client" / "cells" / f"{gp}-{c}-{d}"
    mdir = sd / "m2c" / "cells" / f"{mp}-{c}-{d}"
    g = rj(gdir / "cell.json") or {}
    m = rj(mdir / "m2c.json") or {}
    aud = rj(mdir / "audit.json")
    t = rj(mdir / "third.json") or {}
    rp = (rj(STAGE / "reprove" / "cells" / f"ae-r-{c}-{d}" / "reprove.json") or {}) if layout == "stage-ae" else {}
    out = {"case": c, "draw": d, "layout": layout,
           "present": {"global": bool(g), "m2c": bool(m), "third": bool(t), "reprove": bool(rp)}}
    if not g:
        return out
    prow = coll.row(c, d, host) or {}
    out["collector_row"] = {k: prow.get(k) for k in ("BH", "BH_exact", "M2c", "M2c_source", "F", "helpers", "fork",
                                                     "valid", "pair_invalid")}
    g0 = epoch(g["t0_utc"]) if g.get("t0_utc") else None
    srv = rp.get("server") or {}
    out["reprove"] = {"valid": rp.get("valid"), "laws": ("%d/%d" % (len(srv.get("admitted") or []),
                      len(srv.get("admitted") or []) + len(srv.get("dropped") or []))) if srv else None,
                      "seconds": srv.get("seconds"),
                      "end_case_clock": (rp["end_epoch"] - g0) if (g0 and rp.get("end_epoch")) else None}
    b = t.get("build") or {}
    imp = ((m.get("imports") or {}).get("verified")) or []
    out["helpers"] = {"certified_imported": imp, "n": len(imp), "collector_helpers": prow.get("helpers"),
                      "internal_naming": b.get("internal_naming"), "internal_helpers": b.get("internal_helper_names")}
    fin = m.get("final") or {}
    out["dispatch"] = {"m2": fin.get("dispatch"), "m2_limit": fin.get("limit"), "third": t.get("dispatch3"),
                       "third_lag": t.get("lag_after_m2_dispatch"),
                       "hosts": {"bh": m.get("bh_host"), "m2": m.get("host"), "third": t.get("host")},
                       "three_hosts": t.get("three_hosts"), "third_load": t.get("load_at_dispatch"),
                       "third_gate": t.get("gate_at_dispatch")}
    bh_cred = (((g.get("pair") or {}).get("arms") or {}).get("bh") or {}).get("credited") or {}
    _, gfin = coll.readcell.final_branch(g)
    m_cred = ((aud or {}).get("recomputed") or {}).get("credit") or m.get("credit") or {}
    col = t.get("collect") or {}
    third_valid = bool(col.get("valid")) and bool(rp.get("valid")) and bool(b.get("ok"))
    m2_notrun = None if fin.get("launched") else (fin.get("reason") or m.get("outcome") or "no m2c record")
    third_notrun = None if t.get("launched") else (t.get("reason") or t.get("outcome") or
                                                   ("no third record" if layout == "stage-ae" else "not in this stage"))
    if "elapsed_since_t0" not in g:
        gfin = dict(gfin, launched=True)                # global cell still running: nothing is "not run" yet
        bh_running = "running"
    else:
        bh_running = None
    if not m and mdir.is_dir():
        m2_notrun = "running"
    if not t and mdir.is_dir() and layout == "stage-ae":
        third_notrun = "running"
    finals = {"BH": {}, "M2": {}, "M2-if": {}}
    for o, O in (("rd", "RD"), ("pc", "PC")):
        v = (prow.get("BH") or {}).get(o)
        st = (bh_cred.get(o) or {}).get("stage")
        finals["BH"][O] = {"t": v, "credited": v is not None,
                           "source": bh_source(st, (prow.get("BH_exact") or {}).get(o, True)) if v is not None else None,
                           "not_run": None if v is not None else (bh_running or (None if gfin.get("launched")
                                                                                   else "no BH final launched"))}
        v = (prow.get("M2c") or {}).get(o)
        finals["M2"][O] = {"t": v, "credited": v is not None,
                           "source": (m2_source(m_cred.get(o)) + ("" if prow.get("M2c_source") == "audit" else " ?"))
                           if v is not None else None, "not_run": None if v is not None else m2_notrun}
        pre = ((m_cred.get(o) or {}).get("sources") or {}).get("prefix")
        tm = ((col.get("times") or {}).get(O) or {})
        de = (col.get("determined_epoch") or {}).get(O)
        tf = (de - g0) if (de is not None and g0 and tm.get("status") == "proven" and third_valid) else None
        best = min([(x, s) for x, s in ((pre, "prefix"), (tf, "stamp(third final cf_determined)")) if x is not None],
                   default=None)
        ok = bool(best) and best[0] <= TOTAL
        finals["M2-if"][O] = {"t": best[0] if ok else None, "credited": ok, "source": best[1] if ok else None,
                              "not_run": None if ok else third_notrun, "third_status": tm.get("status"),
                              "third_seconds_from_prove_start": tm.get("s"), "third_case_clock": tf}
    out["finals"] = finals
    out["third"] = {"outcome": t.get("outcome"), "reason": t.get("reason"), "valid": third_valid,
                    "call_notes": col.get("notes"), "jobs": col.get("jobs_evidence")}
    if host and t:
        out["post_checks"] = post_checks(host, t)
    return out


def cell_text(v):
    if v["credited"]:
        return f(v["t"])
    return "n/a (%s)" % v["not_run"] if v.get("not_run") else "—"


def main():
    args = sys.argv[1:]
    vals = {args[i + 1] for i, a in enumerate(args[:-1]) if a in ("--ssh-host", "--layout")}
    plain = [a for a in args if not a.startswith("--") and a not in vals]
    host = args[args.index("--ssh-host") + 1] if "--ssh-host" in args else None
    layout = args[args.index("--layout") + 1] if "--layout" in args else "stage-ae"
    coll = collector(layout)
    if layout == "stage-ae":
        targets = [(c, 5) for c in ([a for a in plain if a in ALL] or ALL)]
    else:
        targets = [(a.rsplit("-", 1)[0], int(a.rsplit("-", 1)[1])) for a in plain
                   if "-" in a and a.rsplit("-", 1)[1].isdigit()]
    rows = [cell_row(c, d, host, layout, coll) for c, d in targets]
    if "--json" in args:
        print(json.dumps(rows, indent=1, sort_keys=True, default=str))
        return
    if not host:
        print("note: no --ssh-host: BH final times are call ends ('~'), not determination stamps")
    if "--summary" in args:
        print("%-5s %-7s %-8s %-8s | %-14s %-14s | %-14s %-14s | %-14s %-14s" % (
            "case", "helpers", "internal", "dispatch", "BH RD", "BH PC", "M2 rf_ram RD", "M2 rf_ram PC",
            "M2 if RD", "M2 if PC"))
        for x in rows:
            if not x["present"]["global"]:
                print("%-5s not started" % x["case"])
                continue
            fz = x["finals"]
            print("%-5s %-7s %-8s %-8s | %-14s %-14s | %-14s %-14s | %-14s %-14s" % (
                x["case"], x["helpers"]["n"], {True: "yes", False: "no"}.get(x["helpers"]["internal_naming"], "-"),
                f(x["dispatch"]["m2"]),
                cell_text(fz["BH"]["RD"]), cell_text(fz["BH"]["PC"]), cell_text(fz["M2"]["RD"]),
                cell_text(fz["M2"]["PC"]), cell_text(fz["M2-if"]["RD"]), cell_text(fz["M2-if"]["PC"])))
        return
    for x in rows:
        if not x["present"]["global"]:
            print(f"{x['case']}-{x['draw']} not started")
            continue
        h, d, rp = x["helpers"], x["dispatch"], x["reprove"]
        print(f"{x['case']}-{x['draw']} reprove valid={rp['valid']} laws={rp['laws']} {f(rp['seconds'])} s "
              f"(ends {f(rp['end_case_clock'])}) | helpers {h['n']} {h['certified_imported']} (collector {h['collector_helpers']}) "
              f"internal={h['internal_naming']} {h['internal_helpers'] or ''} | M2 dispatch {f(d['m2'])} limit {d['m2_limit']} "
              f"| third dispatch {f(d['third'])} (lag {f(d['third_lag'])}) hosts {d['hosts']} three={d['three_hosts']} "
              f"load={d['third_load']} gate={d['third_gate']}")
        for arm in ("BH", "M2", "M2-if"):
            v = x["finals"][arm]
            print("      %-5s RD %-22s [%s]   PC %-22s [%s]" % (arm, cell_text(v["RD"]), v["RD"]["source"] or "-",
                                                          cell_text(v["PC"]), v["PC"]["source"] or "-"))
        th = x["third"]
        print(f"      third: outcome={th['outcome']} valid={th['valid']} reason={th['reason'] or ''} "
              f"notes={th['call_notes']} post={x.get('post_checks')}")


if __name__ == "__main__":
    main()
