#!/usr/bin/env python3
"""Stage AF: screen-proof outcomes and times of every global helper candidate (read only; zero Jasper, zero model).

  python3 -B stage-af/tools/af_helper_times.py [--ssh-host eda-2] [--json] [--write-results]

Sources (the same record layout stage-p/tools-global/readcell.py reads):
  local  <stage>/tools-global/roots/<root>/client/cells/<cell>/cell.json (Stage D: stage-d/tools/roots/...)
         b2.batch1.direct / b2.child.direct  -> the screen verdict of every gate-passing candidate
                                                (proved_global / refuted_global / pending_global; a candidate with
                                                direct = null did not pass the gate and never reached the screen)
         stages["h-proof-<id>"] / stages["child-h-proof-<id>"].call -> the screen call: wall seconds including queue
                                                (elapsed_seconds_including_queue), queue_seconds, engine_jobs,
                                                prove_limit_seconds
         acceptance.json technically_valid      -> validity of the global cell
  server <server_cell>/<root|child>/h-proof-<id>/classification.json native_events[] (one ssh call)
         -> Jasper's engine-local time of the verdict line (status, engine, raw_reason). Engine-local, NOT elapsed.
  No screen proof writes a determination stamp (the detstamp sidecar wraps finals only: <area>/stamps/ holds
  <cell>-final-*.jsonl / -cfinal-*.jsonl); the tool checks this on the server and reports it. The elapsed time of
  a screen is therefore the call's wall time (includes Jasper start-up, elaboration and shutdown).
  Stage Y: the two premise queries of the replayed fork (server records under $A/stage-y/global/sw-y/ry-g-sw-1/).
Completeness: a global cell is read only when cell.json has elapsed_since_t0 and acceptance.json exists; Stage AE
additionally needs "finished cell <case>-5" in stage-ae/dispatch-ae.log. Everything else is listed as skipped.
Nothing is written except, with --write-results, stage-af/RESULTS.md.
"""
import argparse
import base64
import json
import os
from pathlib import Path
import statistics
import subprocess
import time

HERE = Path(__file__).resolve().parent
AF = HERE.parent
L = AF.parent
SIX = ("add", "xori", "srai", "jalr", "bge", "sw")
NEW = ("andi", "sb", "slt")
OUT = {"proved_global": "proved", "refuted_global": "refuted", "pending_global": "pending"}


def cells_main():
    """(stage label, cell id, local cell dir) of every fresh 8-job, 1,800 s global cell in scope (present or not)."""
    out = []
    for st, pre in (("I", "ri"), ("L", "rl"), ("M", "rm")):
        for c in SIX:
            out.append((st, f"{pre}-g-{c}-1", L / f"stage-{st.lower()}" / "tools-global" / "roots" / c / "client" /
                        "cells" / f"{pre}-g-{c}-1"))
    draws = {"add": 3, "xori": 4, "sw": 3, "srai": 2, "jalr": 2, "bge": 2}
    for c in SIX:
        for d in range(1, draws[c] + 1):
            out.append(("P", f"rp-g-{c}-{d}", L / "stage-p" / "tools-global" / "roots" / f"{c}-{d}" / "client" /
                        "cells" / f"rp-g-{c}-{d}"))
    for d, st in ((1, "U"), (2, "Z")):
        for c in NEW:
            out.append((st, f"ru-g-{c}-{d}", L / "stage-u" / "tools-global" / "roots" / f"{c}-{d}" / "client" /
                        "cells" / f"ru-g-{c}-{d}"))
    for c in SIX + NEW:
        out.append(("AE", f"ae-g-{c}-5", L / "stage-ae" / "tools-global" / "roots" / f"{c}-5" / "client" / "cells" /
                    f"ae-g-{c}-5"))
    return out


def cells_d():
    return [("D", f"rd-{c}-1", L / "stage-d" / "tools" / "roots" / c / "client" / "cells" / f"rd-{c}-1") for c in SIX]


def rj(p):
    try:
        return json.loads(Path(p).read_text())
    except (OSError, ValueError):
        return None


def ae_finished():
    try:
        txt = (L / "stage-ae" / "dispatch-ae.log").read_text()
    except OSError:
        return set()
    return {ln.split("finished cell ")[1].strip() for ln in txt.splitlines() if "finished cell " in ln}


def read_cell(stage, cid, d, ae_done):
    rec, acc = rj(d / "cell.json"), rj(d / "acceptance.json")
    if rec is None:
        return None, "no local cell.json (not started or not present)"
    if "elapsed_since_t0" not in rec:
        return None, "cell.json incomplete (no elapsed_since_t0: still running)"
    if acc is None:
        return None, "no acceptance.json yet"
    if stage == "AE" and cid[len("ae-g-"):] not in ae_done:
        return None, "dispatcher has not logged 'finished cell'"
    b2, st = rec.get("b2") or {}, rec.get("stages") or {}
    helpers, gate_only = [], []
    for batch, pre, sdir in (("batch1", "", "root"), ("child", "child-", "child")):
        for hid, v in ((b2.get(batch) or {}).get("direct") or {}).items():
            if v is None:
                gate_only.append({"batch": sdir, "helper": hid})
                continue
            call = (st.get(f"{pre}h-proof-{hid}") or {}).get("call") or {}
            helpers.append({"stage": stage, "cell": cid, "batch": sdir, "helper": hid, "verdict": v,
                            "outcome": OUT.get(v, v), "wall_s": call.get("elapsed_seconds_including_queue"),
                            "queue_s": call.get("queue_seconds"), "jobs": call.get("engine_jobs"),
                            "limit": call.get("prove_limit_seconds"), "run_id": call.get("run_id"),
                            "server_dir": f"{rec['server_cell']}/{sdir}/h-proof-{hid}"})
    return {"stage": stage, "cell": cid, "case": rec.get("case"), "t0_utc": rec.get("t0_utc"),
            "server_cell": rec.get("server_cell"), "valid": acc.get("technically_valid"),
            "budget": rec.get("budget_seconds"), "helpers": helpers, "gate_only": gate_only,
            "batch1_outcome": (b2.get("batch1") or {}).get("outcome"),
            "child_outcome": (b2.get("child") or {}).get("outcome")}, None


REMOTE = r'''
import glob, json, os, sys
req = json.load(sys.stdin)
out = {"native": {}, "stamps": {}, "stage_y": {}}
for d in req["dirs"]:
    try:
        c = json.load(open(d + "/classification.json"))
        out["native"][d] = {"verdict": c.get("verdict"), "events": [{k: e.get(k) for k in
            ("property", "status", "engine", "time", "raw_reason")} for e in c.get("native_events") or []],
            "policy": c.get("policy")}
    except Exception as e:
        out["native"][d] = {"error": repr(e)}
for area in req["areas"]:
    fs = sorted(os.path.basename(f) for f in glob.glob(area + "/stamps/*"))
    out["stamps"][area] = {"n": len(fs), "screen_like": [f for f in fs if "h-proof" in f or "h_proof" in f],
                           "kinds": sorted({f.rsplit("-", 2)[-2] if f.count("-") >= 2 else f for f in fs})}
y = req["stage_y"]
def ld(p):
    try:
        return json.load(open(p))
    except Exception as e:
        return {"error": repr(e)}
bh = ld(y + "/sib-long-child-h_pc_plus4_serial/result.json")
bhc = ld(y + "/sib-long-child-h_pc_plus4_serial/solve/call.json")
m2 = ld(y + "/sib-m2-child-h_pc_plus4_serial.json")
ev = []
rd = (m2.get("call") or {}).get("run_dir")
if rd:
    try:
        ev = [json.loads(l) for l in open(rd + "/events.jsonl") if '"property"' in l]
        ev = [e for e in ev if e.get("event") == "property"]
    except Exception as e:
        ev = [{"error": repr(e)}]
out["stage_y"] = {"bh": {k: bh.get(k) for k in ("verdict", "native", "engine_jobs", "prove_limit_seconds", "timing",
                                                 "premises", "run_id", "status", "diagnostic")},
                  "bh_call": {k: bhc.get(k) for k in ("elapsed_seconds_including_queue", "queue_seconds", "engine_jobs",
                                                       "prove_limit_seconds", "run_id", "outcome")},
                  "m2_call": {k: (m2.get("call") or {}).get(k) for k in ("elapsed_seconds_including_queue",
                              "queue_seconds", "engine_jobs", "prove_limits_seconds", "run_id", "outcome", "purpose")},
                  "m2_premises": m2.get("premises"), "m2_label": m2.get("label"), "m2_native_events": ev}
print(json.dumps(out))
'''


def site_root():
    try:
        root = os.environ.get("CIV_SITE_ROOT") or open(os.path.expanduser("~/.civ_site_root")).read().strip()
    except OSError:
        root = ""
    if not root.startswith("/"):
        raise SystemExit("set CIV_SITE_ROOT (or ~/.civ_site_root) to the absolute project root on the hosts")
    return root


def remote(host, dirs, areas):
    A = site_root() + "/artifacts/boundary-rfram-20261201"
    req = {"dirs": dirs, "areas": areas, "stage_y": A + "/stage-y/global/sw-y/ry-g-sw-1"}
    code = base64.b64encode(REMOTE.encode()).decode()
    p = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=20", host,
                        "ls -a " + A + " >/dev/null 2>&1; python3 -I -c "
                        f"'import base64; exec(base64.b64decode(\"{code}\"))'"],
                       input=json.dumps(req), capture_output=True, text=True, timeout=300)
    try:
        return json.loads(p.stdout)
    except ValueError:
        return {"error": (p.stderr or p.stdout)[-2000:]}


def pct(xs, q):
    """Nearest-rank percentile (q in 0..100) of a sorted list."""
    import math
    if not xs:
        return None
    return xs[max(0, math.ceil(q / 100 * len(xs)) - 1)]


def summary(cells):
    hs = [h for c in cells for h in c["helpers"]]
    n = {k: sum(h["outcome"] == k for h in hs) for k in ("proved", "refuted", "pending")}
    n["other"] = len(hs) - sum(n.values())
    forks = [c["cell"] for c in cells if any(h["outcome"] == "pending" for h in c["helpers"])]
    pt = sorted(h["wall_s"] for h in hs if h["outcome"] == "proved" and h["wall_s"] is not None)
    nat = sorted(h["native_s"] for h in hs if h["outcome"] == "proved" and h.get("native_s") is not None)

    def dist(xs):
        return {"n": len(xs), "min": xs[0] if xs else None, "median": statistics.median(xs) if xs else None,
                "p90": pct(xs, 90), "max": xs[-1] if xs else None,
                "gt10": sum(x > 10 for x in xs), "gt30": sum(x > 30 for x in xs), "gt50": sum(x > 50 for x in xs)}
    return {"cells": len(cells), "helpers": len(hs), **n, "fork_cells": forks,
            "cells_zero_screened": [c["cell"] for c in cells if not c["helpers"]],
            "proved_wall": dist(pt), "proved_native": dist(nat),
            "proved_missing_wall": sum(1 for h in hs if h["outcome"] == "proved" and h["wall_s"] is None),
            "jobs": sorted({h["jobs"] for h in hs}, key=str), "limits": sorted({h["limit"] for h in hs}, key=str),
            "nonproved": [{k: h.get(k) for k in ("cell", "helper", "outcome", "wall_s", "native_s", "native_engine",
                                                  "native_status", "native_reason")}
                          for h in hs if h["outcome"] != "proved"]}


def collect(host):
    ae_done = ae_finished()
    main_cells, d_cells, skipped = [], [], []
    for group, lst in ((main_cells, cells_main()), (d_cells, cells_d())):
        for st, cid, d in lst:
            c, why = read_cell(st, cid, d, ae_done)
            if c:
                group.append(c)
            else:
                skipped.append({"stage": st, "cell": cid, "reason": why})
    allc = main_cells + d_cells
    rem = {}
    if host:
        dirs = [h["server_dir"] for c in allc for h in c["helpers"]]
        areas = sorted({str(Path(c["server_cell"]).parent) for c in allc})
        rem = remote(host, dirs, areas)
    for c in allc:
        for h in c["helpers"]:
            nv = (rem.get("native") or {}).get(h["server_dir"]) or {}
            ev = (nv.get("events") or [None])[0] or {}
            h["native_verdict_matches"] = (nv.get("verdict") == h["verdict"]) if nv and "error" not in nv else None
            h["native_n_events"] = len(nv.get("events") or [])
            h["native_s"] = float(ev["time"]) if ev.get("time") not in (None, "") else None
            h["native_engine"], h["native_status"], h["native_reason"] = (ev.get("engine"), ev.get("status"),
                                                                           ev.get("raw_reason"))
            h["native_error"] = nv.get("error")
    return {"generated": time.strftime("%Y-%m-%d %H:%M:%S %Z"), "ssh_host": host, "main": main_cells,
            "stage_d": d_cells, "skipped": skipped, "summary_main": summary(main_cells),
            "summary_d": summary(d_cells),
            "per_stage": {st: summary([c for c in main_cells if c["stage"] == st])
                          for st in ("I", "L", "M", "P", "U", "Z", "AE")},
            "stamps": rem.get("stamps"), "stage_y": rem.get("stage_y"), "remote_error": rem.get("error")}


def f(x, nd=1):
    return "—" if x is None else f"{x:.{nd}f}"


def md(r):
    s, d = r["summary_main"], r["summary_d"]
    L_ = []
    a = L_.append
    a("# Stage AF results — screen proofs of the global helper candidates, and the fork count")
    a("")
    a(f"Generated {r['generated']} (system clock) by `stage-af/tools/af_helper_times.py --ssh-host {r['ssh_host']}`. "
      "Read only: no Jasper session, no model call, no existing file changed.")
    a("")
    a("**Time columns.** No screen proof writes a determination stamp (the stamp sidecar wraps finals only; checked "
      "on the server, below). Every screen time here is therefore the **call wall time** "
      "(`elapsed_seconds_including_queue` of the `h-proof` call: Jasper start-up, elaboration, proof, shutdown; queue "
      "≤ 0.03 s). The second column, **native**, is Jasper's engine-local time on the verdict line "
      "(`classification.json` `native_events[].time`); it is engine-local, not elapsed, and is shown only beside the "
      "wall time. Screen limit 60 s (`prove_limit_seconds`); a pending screen ends by the time limit.")
    a("")
    a("A **fork** = a cell with at least one gate-passing helper still pending at the end of its screen. Candidates "
      "that failed the gate (`direct = null`) never reached the screen and are not counted.")
    a("")
    a("## 1. Totals — fresh global cells, eight engine jobs, 1,800 s clock (Stages I, L, M, P, U, Z, AE)")
    a("")
    a("| Cells | Helpers screened | Proved | Refuted | Pending | Cells with a pending helper (forks) | Cells with no helper screened |")
    a("|---|---|---|---|---|---|---|")
    a(f"| {s['cells']} | {s['helpers']} | {s['proved']} | {s['refuted']} | {s['pending']} | {len(s['fork_cells'])} "
      f"({', '.join(s['fork_cells']) or 'none'}) | {len(s['cells_zero_screened'])} "
      f"({', '.join(s['cells_zero_screened']) or 'none'}) |")
    a("")
    a(f"Engine jobs of the screen calls: {s['jobs']}; screen limits: {s['limits']} s. "
      f"Proved helpers without a recorded call wall time: {s['proved_missing_wall']}.")
    a("")
    a("## 2. Distribution of the proved helpers' screen times")
    a("")
    a("Nearest-rank 90th percentile; median by the usual midpoint rule.")
    a("")
    a("| Time | n | min | median | p90 | max | > 10 s | > 30 s | > 50 s |")
    a("|---|---|---|---|---|---|---|---|---|")
    for lab, k in (("call wall (elapsed)", "proved_wall"), ("native, engine-local (not elapsed)", "proved_native")):
        x = s[k]
        a(f"| {lab} | {x['n']} | {f(x['min'])} | {f(x['median'])} | {f(x['p90'])} | {f(x['max'])} | {x['gt10']} | "
          f"{x['gt30']} | {x['gt50']} |")
    a("")
    a("Non-proved screens:")
    a("")
    a("| Cell | Helper | Outcome | Call wall s | Native s | Engine | Native status / reason |")
    a("|---|---|---|---|---|---|---|")
    for h in s["nonproved"]:
        a(f"| {h['cell']} | `{h['helper']}` | {h['outcome']} | {f(h['wall_s'])} | {f(h['native_s'])} | "
          f"{h['native_engine'] or '—'} | {h['native_status'] or '—'} / {h['native_reason'] or '—'} |")
    a("")
    a("## 3. Per stage")
    a("")
    a("| Stage | Cells | Screened | Proved | Refuted | Pending | Forks | Proved wall: min / median / max | > 30 s | > 50 s |")
    a("|---|---|---|---|---|---|---|---|---|---|")
    for st, x in r["per_stage"].items():
        w = x["proved_wall"]
        a(f"| {st} | {x['cells']} | {x['helpers']} | {x['proved']} | {x['refuted']} | {x['pending']} | "
          f"{len(x['fork_cells'])} | {f(w['min'])} / {f(w['median'])} / {f(w['max'])} | {w['gt30']} | {w['gt50']} |")
    a("")
    a("Cells covered (validity = `acceptance.json` `technically_valid` of the global cell; t0 is UTC, so the "
      "2026-12-03 UTC Stage AE starts are the evening of December 2 PST):")
    a("")
    a("| Stage | Cell | t0 (UTC) | Valid | Screened | Root batch | Child batch |")
    a("|---|---|---|---|---|---|---|")
    for c in r["main"]:
        a(f"| {c['stage']} | {c['cell']} | {c['t0_utc']} | {c['valid']} | {len(c['helpers'])} | {c['batch1_outcome']} | "
          f"{c['child_outcome']} |")
    a("")
    g = [(c["cell"], x) for c in r["main"] + r["stage_d"] for x in c["gate_only"]]
    a("Candidates that did not pass the gate (not screened, not counted): " +
      (", ".join(f"{cid} `{x['helper']}` ({x['batch']})" for cid, x in g) or "none") + ".")
    a("")
    a("## 4. Stage D — a different setting (two engine jobs, 900 s clock), not pooled")
    a("")
    a("| Cells | Helpers screened | Proved | Refuted | Pending | Forks | Screen jobs | Proved wall: min / median / p90 / max | > 10 s | > 30 s | > 50 s |")
    a("|---|---|---|---|---|---|---|---|---|---|---|")
    w = d["proved_wall"]
    a(f"| {d['cells']} | {d['helpers']} | {d['proved']} | {d['refuted']} | {d['pending']} | {len(d['fork_cells'])} | "
      f"{d['jobs']} | {f(w['min'])} / {f(w['median'])} / {f(w['p90'])} / {f(w['max'])} | {w['gt10']} | {w['gt30']} | "
      f"{w['gt50']} |")
    wn = d["proved_native"]
    a("")
    a(f"Stage D native (engine-local) of the proved: min {f(wn['min'])}, median {f(wn['median'])}, p90 {f(wn['p90'])}, "
      f"max {f(wn['max'])} s. Cells: " + ", ".join(f"{c['cell']} (valid {c['valid']}, {len(c['helpers'])})"
                                                   for c in r["stage_d"]) + ".")
    a("")
    y = r.get("stage_y") or {}
    a("## 5. Stage Y — the one natural fork (Stage M `rm-g-sw-1`, `h_pc_plus4_serial`) and its no-model replay")
    a("")
    orig = next((h for c in r["main"] for h in c["helpers"] if c["cell"] == "rm-g-sw-1"
                 and h["helper"] == "h_pc_plus4_serial"), None)
    if orig:
        a(f"Original Stage M screen (connected design, no premises, {orig['jobs']} jobs, limit {orig['limit']} s): "
          f"{orig['outcome']}; call wall {f(orig['wall_s'], 2)} s; native {orig['native_status']} "
          f"({orig['native_reason']}) on engine {orig['native_engine']} at {f(orig['native_s'], 2)} s engine-local.")
        a("")
    bh, bc, mc = y.get("bh") or {}, y.get("bh_call") or {}, y.get("m2_call") or {}
    mev = (y.get("m2_native_events") or [{}])[0]
    a("Replay (Stage Y, eda-3, December 2 16:33–16:38 UTC), helper H proved under the certified premises "
      f"S = {bh.get('premises')}:")
    a("")
    a("| Route | Where H is proved | Jobs | Limit s | Verdict | Call wall s (incl. queue) | Native s (engine-local) | Engine | Tool total s |")
    a("|---|---|---|---|---|---|---|---|---|")
    nat = bh.get("native") or {}
    a(f"| BH (`prem.py bh`, run `{bc.get('run_id')}`) | connected design, under S | {bc.get('engine_jobs')} | "
      f"{bc.get('prove_limit_seconds')} | {bh.get('verdict')} | {f(bc.get('elapsed_seconds_including_queue'), 2)} | "
      f"{f(float(nat['time']) if nat.get('time') else None, 2)} | {nat.get('engine')} | "
      f"{f((bh.get('timing') or {}).get('total_seconds'), 2)} |")
    a(f"| M2 (`prem.py m2`, run `{mc.get('run_id')}`) | `rf_ram` cut, Q = H under S | {mc.get('engine_jobs')} | "
      f"{(mc.get('prove_limits_seconds') or {}).get('consumer')} | {mev.get('status')} | "
      f"{f(mc.get('elapsed_seconds_including_queue'), 2)} | {f(float(mev['time']) if mev.get('time') else None, 2)} | "
      f"{mev.get('engine')} | — |")
    a("")
    a("As stage-y/RESULTS.md records on the branch clocks: H query dispatch → end 644.4 → 678.7 (BH) and "
      "644.4 → 676.5 (M2) virtual case-clock seconds. Note: the replay's H proofs ran under the three certified premises "
      "at two jobs with a 300 s limit; the original Stage M screen ran without premises at eight jobs with 60 s.")
    a("")
    a("## 6. Stamp check and coverage")
    a("")
    for area, v in sorted((r.get("stamps") or {}).items()):
        A = site_root() + "/artifacts/boundary-rfram-20261201"
        a(f"- `{area.replace(A, '$A')}/stamps/`: {v['n']} files, screen-like {v['screen_like'] or 'none'}")
    a("")
    a("Not covered (skipped, with reason):")
    a("")
    for x in r["skipped"]:
        a(f"- Stage {x['stage']} `{x['cell']}`: {x['reason']}")
    if r.get("remote_error"):
        a(f"- remote read error: {r['remote_error']}")
    a("")
    a("Out of scope by id: Stage D `rh-sw-1` (not an `rd-` cell). Stage Y's copy of `rm-g-sw-1` (a replay) is not "
      "pooled. Stage P `rp-g-xori-3` is included as a global cell (its M2-con pair was invalid by transport, the global "
      "cell itself is valid); `rp-g-xori-4` is its registered technical repeat and is also listed.")
    a("")
    a("## Appendix — every screened helper")
    a("")
    a("| Stage | Cell | Batch | Helper | Outcome | Call wall s | Native s | Engine | Jobs | Limit | Run id |")
    a("|---|---|---|---|---|---|---|---|---|---|---|")
    for c in r["main"] + r["stage_d"]:
        for h in c["helpers"]:
            a(f"| {h['stage']} | {h['cell']} | {h['batch']} | `{h['helper']}` | {h['outcome']} | {f(h['wall_s'], 2)} | "
              f"{f(h['native_s'], 2)} | {h['native_engine'] or '—'} | {h['jobs']} | {h['limit']} | `{h['run_id']}` |")
    mism = [h for c in r["main"] + r["stage_d"] for h in c["helpers"] if h["native_verdict_matches"] is False
            or h["native_error"] or h["native_n_events"] != 1]
    a("")
    a("Record checks: classification verdict differs from cell.json, unreadable, or not exactly one native event: " +
      (", ".join(f"{h['cell']} {h['helper']} ({h['native_error'] or h['native_n_events']})" for h in mism) or "none") + ".")
    return "\n".join(L_) + "\n"


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--ssh-host")
    p.add_argument("--json", action="store_true")
    p.add_argument("--write-results", action="store_true")
    a = p.parse_args(argv)
    r = collect(a.ssh_host)
    if a.json:
        print(json.dumps(r, indent=1, default=str))
    else:
        print(md(r))
    if a.write_results:
        (AF / "RESULTS.md").write_text(md(r))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
