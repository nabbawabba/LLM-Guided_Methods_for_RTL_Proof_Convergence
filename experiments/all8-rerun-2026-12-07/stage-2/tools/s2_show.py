#!/usr/bin/env python3
"""All-8 rerun stage 2 reader and validity checks (client side, read only except the saved verdicts under
stage-2/checks and stage-2/bhs; zero Jasper, zero model). Nothing happens at import.

A copy of Stage AW's aw_show.py (sha256 in pins.json; never imported or edited) with Stage AW's paired reader
(aw_pair.py) and BH-S table (bhs_table.py) folded in. Changes: pin b5c2476 / worktree all8-rerun-20261207; cell ids
s2c-...; and the width rules below. A schedule-C cell is VALID only when checked with --ssh-host (the server width
audit must run); without it the verdict is LOCAL-ONLY and the cell does not count in a table.

  python3 -B s2_show.py status [--rehearsal] [--ssh-host eda-N]              # one row per schedule-C cell
  python3 -B s2_show.py check CELL [CELL ...] --ssh-host eda-N [--json] [--save] [--a8-audit]
  python3 -B s2_show.py bhs-check [--draw 22] --ssh-host eda-N [--save] [--a8-audit]  # BH-S runs: validity incl. width
  python3 -B s2_show.py table --draw 22                                     # BH alone | BH-S 450 | BH-S 600 | BH-S+ C
  python3 -B s2_show.py turns [CELL ...]                                    # model turns per lane, cost

Width rules (all-8; any failure makes the cell or session INVALID):
  * every stage with a call.json (P0, SST, gate, h-proof, retry of every lane round) recorded engine_jobs 8, every
    init returned consumer_jobs 8 and h_proof_jobs 8 (local record); the record's stop is not `width_binding`;
  * with --ssh-host: every lane run's flow.json pins consumer_jobs 8 and h_proof_jobs 8 (re-derived on the server),
    and `s2_server.py audit --dir <server cell>` finds every native run the cell references at manifest 8, console
    proofgrid_max_jobs 8 and native readback 8 (start and end; end may be missing only in a stopped track), and
    job/job.json at engine_jobs 8; --a8-audit also runs stage-1's a8_audit.py on the server cell when it exists;
  * BH-S: the session's one() (manifest 8, call 8, console 8, readback 8 at start and end, worktree b5c2476 clean).

Stage AW's validity rules (kept):

Validity of a schedule-C cell (PROTOCOL.md):
  * the controller ended without a stop; server head 3844f11, clean, peer and server tools equal at preflight; pools /
    helpers files unchanged since the run; recert valid; policy C, frozen driver;
  * track F ran (except a --no-f rehearsal) and every launched track ended with a valid result; a track reported as
    stopped had a stop request recorded; every credit given by a track or union retry has a determination stamp;
  * every Jasper step that is not ruled out by a round rule returned rc 0; every request has candidate cap 2, no
    anomaly listing and no seed expression; every direct proof ran at 8 jobs; with --ssh-host, every lane run carries
    the cell's seed file, h_proof_jobs 8, SST depth 3 after round 1, the cap flags on capped rounds, and
    `serv_global summary` lists no stage problem;
  * every model turn is accounted for: answered (response and provider artifacts present), timed out / failed, or
    abandoned (seconds recorded);
  * peak Jasper sessions of the cell (from the step and track intervals) <= 2.
"""
import ast
import json
import re
import os
from pathlib import Path
import shlex
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
import s2_paths as SP                                  # noqa: E402
STAGE = SP.STAGE
L = SP.OLD
FP = SP.FP
WT = FP + "/" + SP.WORKTREE
COMMIT = SP.COMMIT
CASES9 = SP.CASES9
DRIVERS = SP.DRIVERS
JASPER_STEPS = ("p0", "sst", "gate", "retry", "recert")
SSH_OPTS = ["-o", "BatchMode=yes", "-o", "ConnectTimeout=20", "-o", "ServerAliveInterval=30"]
T_POOL, LIMIT = 600.0, 1800.0
CHECKS = STAGE / "checks"
ENV = dict(os.environ, PATH=str(SP.SSH_BIN) + ":" + os.environ.get("PATH", ""))
sys.dont_write_bytecode = True


def cdir(cell, rehearsal=None):
    rehearsal = cell.startswith("X-") if rehearsal is None else rehearsal
    return STAGE / "p2" / ("rehearsal/cells" if rehearsal else "cells") / cell


def load(cell):
    p = cdir(cell) / "cell.json"
    return json.loads(p.read_text()) if p.is_file() else None


def telemetry(cell):
    p = cdir(cell) / "telemetry.jsonl"
    return [json.loads(x) for x in p.read_text().splitlines() if x.strip()] if p.is_file() else []


def ssh(host, cmd):
    p = subprocess.run(["ssh", *SSH_OPTS, host, "bash -c " + shlex.quote(cmd)], capture_output=True, env=ENV)
    return p.returncode, p.stdout.decode(errors="replace"), p.stderr.decode(errors="replace")


def sha256(p):
    import hashlib
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def is_jasper(label):
    return "h-proof-" in label or label.startswith("uretry") or label.split("-")[-1] in JASPER_STEPS


def intervals(rec, tele):
    """[(start, end, what)] of every Jasper-holding step and track, session seconds."""
    out = []
    for r in tele:
        if r.get("kind") == "civ" and r.get("start_t") is not None and is_jasper(r.get("label", "")):
            out.append((r["start_t"], r["start_t"] + r["wall"], r["label"]))
    for name, tr in (rec.get("tracks") or {}).items():
        if tr.get("dispatch_t") is None or tr.get("not_launched"):
            continue
        end = tr.get("end_t")
        if end is None:
            end = rec.get("elapsed_session_s") or tr["dispatch_t"]
        out.append((tr["dispatch_t"], end, "track " + name))
    return out


def peak(iv):
    ev = sorted([(s, 1) for s, _, _ in iv] + [(e, -1) for _, e, _ in iv], key=lambda x: (x[0], x[1]))
    cur = best = 0
    for _, k in ev:
        cur += k
        best = max(best, cur)
    return best


def check(cell, host=None, a8_audit=False):
    rec = load(cell)
    n, notes = [], []
    if rec is None:
        return {"cell": cell, "valid": False, "problems": ["no local cell record"]}
    if not rec.get("ended_utc"):
        return {"cell": cell, "valid": None, "problems": ["not ended"]}
    if rec.get("stop"):
        n.append("controller stop: %s" % rec["stop"].get("outcome"))
    if rec.get("server_head") != COMMIT:
        n.append("server head %s" % rec.get("server_head"))
    if (rec.get("policy") or {}).get("version") != "C":
        n.append("not a schedule-C record")
    if rec.get("stage") != "A8-S2" or rec.get("engine_jobs_required") != 8:
        n.append("not an all-8 stage-2 record")
    if (rec.get("stop") or {}).get("outcome") == "width_binding":
        n.append("WIDTH: the controller stopped on a width binding: %s" % rec["stop"])
    for label, st in (rec.get("stages") or {}).items():
        if "call" in st and (st.get("rc") == 0 or st.get("call")) and (st.get("call") or {}).get("engine_jobs") != 8:
            n.append("WIDTH: stage %s engine_jobs %s" % (label, (st.get("call") or {}).get("engine_jobs")))
        if "width" in st and st["width"] != {"consumer_jobs": 8, "h_proof_jobs": 8}:
            n.append("WIDTH: init %s returned %s" % (label, st["width"]))
        if label.endswith("init") and label != "start" and st.get("rc") == 0 and "width" not in st:
            n.append("WIDTH: init %s has no recorded width" % label)
    if DRIVERS.get(rec.get("case")) != rec.get("driver"):
        n.append("driver %s is not the frozen driver of %s" % (rec.get("driver"), rec.get("case")))
    pol = rec.get("policy") or {}
    T = float(pol.get("T", 600))
    if set(rec.get("lanes") or {}) != set("AB"[:int(pol.get("lanes", 2))]) or \
            any(t.get("lane") not in (rec.get("lanes") or {}) for t in rec.get("turns") or []):
        n.append("lanes recorded %s differ from policy lanes %s" % (sorted(rec.get("lanes") or {}), pol.get("lanes")))
    if rec.get("pool_key", "").rsplit("-T", 1)[-1] != "%d" % T or (rec.get("clock") or {}).get("t_share") != T:
        n.append("pool key %s / clock %s differ from policy T %d" % (rec.get("pool_key"),
                                                                     (rec.get("clock") or {}).get("t_share"), T))
    for t, c in (rec.get("credits") or {}).items():
        if abs(c.get("case_s", 0) - c.get("session_s", 0) - T) > 0.01:
            n.append("credit %s case second is not T + session second" % t)
    for f, k in (("pools_file", "pools_sha256"), ("helpers_file", "helpers_sha256")):
        if not Path(rec[f]).is_file() or sha256(rec[f]) != rec[k]:
            n.append("%s changed since the run" % f)
    if not (rec.get("recert") or {}).get("valid"):
        n.append("recert invalid: %s" % (rec.get("recert") or {}).get("problems"))
    opts = rec.get("rehearsal_options") or {}
    tracks = rec.get("tracks") or {}
    if not opts.get("no_f") and "F" not in tracks and not rec.get("stop"):
        n.append("track F did not run")
    for name, tr in tracks.items():
        st = tr.get("state")
        if st in ("not_run", "skipped_time"):
            continue
        if st != "ended":
            n.append("track %s state %s" % (name, st))
            continue
        if not tr.get("valid"):
            n.append("track %s invalid: %s" % (name, tr.get("problems")))
        if tr.get("stopped") and not tr.get("stop_requests"):
            n.append("track %s stopped without a recorded stop request" % name)
    for t, c in (rec.get("credits") or {}).items():
        how = c.get("how", "")
        if (how in tracks or how.startswith("uretry")) and c.get("stamp_epoch") is None:
            n.append("credit %s by %s has no determination stamp" % (t, how))
    allowed, ruled = set(), set()
    for r in rec.get("rounds") or []:
        pre = ("" if r["lane"] == "A" else "b-") + ("" if r["batch"] == 1 else ("child-" if r.get("kind") == "child"
                                                                                 else "ag%d-" % r["batch"]))
        if r.get("outcome") == "no_admitted_helper":
            allowed.add(pre + "gate")
        if str(r.get("outcome", "")).startswith("stage_refused:"):
            ruled.add(r["outcome"][len("stage_refused:"):])
        q = r.get("request")
        if q and (q.get("max_candidates") != 2 or q.get("anomaly_listing") or q.get("seed_expressions_in_request")):
            n.append("lane %s round %d request cap %s anomaly %s seeds shown %s" % (
                r["lane"], r["batch"], q.get("max_candidates"), q.get("anomaly_listing"),
                q.get("seed_expressions_in_request")))
    for label, st in (rec.get("stages") or {}).items():
        if st.get("rc") in (0, None) or label in allowed:
            continue
        if label in ruled:
            notes.append("stage %s refused; recorded as the round's outcome (ends that lane)" % label)
        else:
            n.append("stage %s rc %s" % (label, st.get("rc")))
        call = st.get("call") or {}
        if "h-proof-" in label and call and call.get("engine_jobs") != 8:
            n.append("stage %s engine jobs %s" % (label, call.get("engine_jobs")))
    for u in rec.get("union_retries") or []:
        if u.get("status") == "ran" and not u.get("valid"):
            n.append("union retry %s invalid: %s" % (u.get("batch"), u.get("problems")))
    D = cdir(cell)
    for t in rec.get("turns") or []:
        if t.get("rehearsal"):
            continue
        if t.get("answered"):
            if not (D / ("%s-response.json" % t["label"])).is_file() or \
                    not (D / ("%s-model" % t["label"])).is_dir():
                n.append("turn %s answered but artifacts missing" % t["label"])
        elif t.get("wall_s") is None:
            n.append("turn %s has no seconds" % t["label"])
    for pid in rec.get("turn_pids") or []:                  # provider process groups must be gone
        try:
            os.killpg(pid, 0)
            n.append("turn process group %d still alive" % pid)
        except (ProcessLookupError, PermissionError, OSError):
            pass
    pk = peak(intervals(rec, telemetry(cell)))
    if pk > 2:
        n.append("peak Jasper sessions %d > 2" % pk)
    server = {}
    runs = [r["run"] for r in rec.get("rounds") or []]
    if host and runs:
        prog = r'''
import json, sys
from civ import serv_global as g
out = {}
for d in sys.argv[1:]:
    try:
        f = g.flow_record(d)
        s = g.summary(d)
        probs = {k: v.get("problems") for k, v in s.items() if isinstance(v, dict) and v.get("problems")}
        out[d] = {"seed_sha256": (f.get("seed_helpers") or {}).get("sha256"), "anomaly": f.get("anomaly_listing"),
                  "h_proof_jobs": f.get("h_proof_jobs"), "consumer_jobs": f.get("consumer_jobs"),
                  "sst_depth": f.get("sst_depth"),
                  "cap": f.get("h_batch_cap"), "batch": f.get("batch"), "problems": probs}
    except Exception as exc:
        out[d] = {"error": repr(exc)}
print(json.dumps(out))
'''
        code, so, se = ssh(host, f"cd {WT} && PYTHONPATH=.:src python3 -B -c {shlex.quote(prog)} "
                                 + " ".join(shlex.quote(x) for x in runs))
        try:
            server = json.loads(so.strip().splitlines()[-1])
        except (ValueError, IndexError):
            n.append("server re-derivation failed: %s" % se[-300:])
        seeds = (rec.get("recert") or {}).get("seeds_sha256")
        for r in rec.get("rounds") or []:
            f = server.get(r["run"]) or {}
            tag = "lane %s round %d" % (r["lane"], r["batch"])
            if "sst" not in r:                               # stopped before its SST: nothing to re-derive
                continue
            if "error" in f:
                n.append("%s run: %s" % (tag, f["error"]))
                continue
            if f.get("seed_sha256") != seeds:
                n.append("%s seed sha differs" % tag)
            if f.get("anomaly") or f.get("h_proof_jobs") != 8 or f.get("consumer_jobs") != 8:
                n.append("%s flags anomaly %s h_proof_jobs %s consumer_jobs %s" % (
                    tag, f.get("anomaly"), f.get("h_proof_jobs"), f.get("consumer_jobs")))
            if r["batch"] > 1 and f.get("sst_depth") != 3:
                n.append("%s sst depth %s" % (tag, f.get("sst_depth")))
            if r.get("kind") == "capped" and (f.get("cap"), f.get("batch")) != (4, r["batch"]):
                n.append("%s cap flags %s/%s" % (tag, f.get("cap"), f.get("batch")))
            if f.get("problems"):
                n.append("%s stage problems %s" % (tag, sorted(f["problems"])))
    audit = None
    if host:
        code, so, se = ssh(host, "cd %s && PYTHONPATH=.:src python3 -B %s/s2_server.py audit --dir %s" % (
            shlex.quote(WT), shlex.quote(SP.SERVER_TOOLS), shlex.quote(rec.get("server_cell") or "/nonexistent")))
        try:
            audit = json.loads(so.strip().splitlines()[-1])
        except (ValueError, IndexError):
            audit = {"ok": False, "bad": ["audit unreadable rc %s: %s" % (code, se[-300:])]}
        if not audit.get("ok"):
            n.append("WIDTH AUDIT FAILED: %s" % json.dumps(audit.get("bad"))[:1500])
        if a8_audit:
            a8 = run_a8_audit(host, rec.get("server_cell"))
            audit["a8_audit"] = a8
            if a8.get("ran") and not a8.get("ok"):
                rest, stopped = a8_stopped_only(a8, audit.get("ok"))
                if rest:
                    n.append("stage-1 a8_audit not ok: %s" % json.dumps(a8)[:800])
                else:
                    a8["accepted_stopped_tracks"] = stopped
                    notes.append("stage-1 a8_audit flags only stopped F/F2 runs whose readback is the start line at 8 "
                                 "and no end line (stopped by design; our audit checked outcome interrupted): %s"
                                 % stopped)
    else:
        notes.append("LOCAL-ONLY: no --ssh-host, the server width audit did not run; not valid for a table")
    out = {"cell": cell, "valid": (not n) if host else (False if n else None), "local_only": not host,
           "problems": n, "notes": notes, "peak_jasper_sessions": pk, "server_checked": bool(server),
           "width_audit": None if audit is None else {k: audit.get(k) for k in ("ok", "runs", "flows", "jobs", "bad",
                                                                                 "notes", "a8_audit")},
           "checked_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    return out


A8_START = "at=start requested=8 max_jobs=8 max_local_jobs=8"
A8_STOPPED = re.compile(r"^(\S+) \((a8s2-[A-Za-z0-9_.-]+-F2?)\): native readback (\[.*\]) != ")


def a8_stopped_only(a8, own_ok):
    """Split stage-1 a8_audit problems into (others, accepted). A problem is accepted only when our own server audit
    passed (it requires the start line and allows a missing end line only for a run whose outcome is interrupted),
    the run is a stoppable track F or F2 of a stage-2 cell, and its readback is exactly the start line at 8."""
    rest, ok = [], []
    for b in a8.get("bad") or ["(no problem list)"]:
        m = A8_STOPPED.match(str(b))
        try:
            lines = ast.literal_eval(m.group(3)) if m else None
        except (ValueError, SyntaxError):
            lines = None
        if own_ok and m and lines == [A8_START]:
            ok.append(m.group(1))
        else:
            rest.append(b)
    return rest, ok


def run_a8_audit(host, server_cell):
    """stage-1's width audit (INTERFACE.md), if its entry point exists locally; run from the client as documented."""
    tool = SP.STAGE1 / "tools" / "a8_audit.py"
    if not tool.is_file():
        return {"ran": False, "note": "stage-1/tools/a8_audit.py does not exist yet"}
    p = subprocess.run([sys.executable, "-B", str(tool), "--host", host, "--server-cell", server_cell],
                       capture_output=True, text=True, env=ENV, timeout=900)
    try:
        doc = json.loads(p.stdout)
    except ValueError:
        doc = {"stdout_tail": p.stdout[-600:]}
    return {"ran": True, "rc": p.returncode, "ok": p.returncode == 0 and doc.get("ok") is True,
            "bad": doc.get("problems") or doc.get("bad"), "n_runs": (doc.get("counts") or {}).get("runs"), "stderr_tail": p.stderr[-300:]}


def verdict_line(v):
    """One line per cell: VALID / INVALID / NOT ENDED, the peak, whether the server re-derivation ran, problems."""
    word = {True: "VALID", False: "INVALID", None: "NOT ENDED"}[v.get("valid")]
    if v.get("local_only") and v.get("valid") is not False and v.get("problems") is not None and \
            "not ended" not in (v.get("problems") or []):
        word = "LOCAL-ONLY (no server width audit; run with --ssh-host)"
    extra = "" if v.get("valid") else " problems: " + "; ".join(v.get("problems") or [])
    srv = "server re-derivation checked" if v.get("server_checked") else "server re-derivation not run (no --ssh-host, or no helper round)"
    return "%s: %s (peak Jasper sessions %s; %s)%s" % (v["cell"], word, v.get("peak_jasper_sessions"), srv, extra)


def row(cell):
    rec = load(cell) or {}
    lanes = {}
    for r in rec.get("rounds") or []:
        lanes.setdefault(r["lane"], []).append("%d:%s %d/%d/%d" % (r["batch"], r.get("kind"), len(r.get("candidates")
                                                                                                      or []),
                                                                  len(r.get("eligible") or []),
                                                                  len(r.get("certified") or [])))
    turns = rec.get("turns") or []
    cr = rec.get("credits") or {}
    return {"cell": cell, "state": "ended" if rec.get("ended_utc") else ("running" if rec else "none"),
            "case": rec.get("case"), "pool_key": rec.get("pool_key"), "host": rec.get("host"),
            "tracks": {k: v.get("state") for k, v in (rec.get("tracks") or {}).items()},
            "l": (rec.get("l") or {}).get("started"), "l_reason": (rec.get("l") or {}).get("reason"),
            "lanes": lanes, "turns": "%d answered / %d not" % (sum(1 for t in turns if t.get("answered")),
                                                               sum(1 for t in turns if not t.get("answered"))),
            "end": (rec.get("end") or {}).get("reason"), "outcome": rec.get("outcome"),
            "RD": "%.1f (%s)" % (cr["rd"]["case_s"], cr["rd"]["how"]) if (cr.get("rd") or {}).get("credited") else "-",
            "PC": "%.1f (%s)" % (cr["pc"]["case_s"], cr["pc"]["how"]) if (cr.get("pc") or {}).get("credited") else "-"}


def turns_report(cells):
    out = {}
    for cell in cells:
        rec = load(cell) or {}
        sess, rows = {}, []
        for t in rec.get("turns") or []:
            f = cdir(cell) / ("%s-model" % t["label"]) / "stdout.json"
            u = {}
            try:
                j = json.loads(f.read_text())
                u = {"duration_s": j.get("duration_ms", 0) / 1000.0, "cost_cumulative": j.get("total_cost_usd"),
                     "usage": j.get("usage")}
                s = j.get("session_id")
                sess[s] = max(sess.get(s, 0.0), j.get("total_cost_usd") or 0.0)
            except (OSError, ValueError):
                pass
            rows.append(dict(t, **u))
        out[cell] = {"turns": rows, "sessions": len(sess), "cost_usd": round(sum(sess.values()), 4)}
    return out


# ---------------------------------------------------------------- BH-S runs (Stage AV / AW bhs_table, copied) -------
def bhs_collect(host):
    """Every listed BH-S run on the server, Stage AV's one() with the all-8 width checks (zero Jasper)."""
    p = subprocess.run(["ssh", "-n", *SSH_OPTS, host, "python3 -I %s/tools/s2_bhs_server.py collect" % SP.SERVER_BHS],
                       capture_output=True, text=True, timeout=900, env=ENV)
    return json.loads(p.stdout)


def bhs_runs(path=None):
    path = Path(path or STAGE / "bhs" / "collect.json")
    return {r["id"]: r for r in json.loads(path.read_text())["runs"]} if path.is_file() else {}


def pool_time(T, k, r):
    """(T + session seconds or None, note): bhs_table.pool_time, unchanged."""
    if not r or r.get("state") != "ended":
        return None, (r or {}).get("state", "not run")
    if not r.get("valid"):
        return None, "INVALID"
    res = (r.get("result") or {}).get(k.upper()) or {}
    if res.get("proved") and res.get("session_s") is not None:
        t = T + res["session_s"]
        return (t, "pool") if t <= LIMIT else (None, "pool verdict after 1,800")
    return None, "pool: %s" % res.get("status", "not proved")


def bhs_credits(d, T, own, by):
    """bhs_table.credits, unchanged: own BH time if <= T, else T + the pool session's stamped seconds if <= 1,800."""
    s, notes = {}, {}
    for c in CASES9:
        r = by.get(SP.bhs_id(d, T, c))
        s[c] = {}
        for k in ("rd", "pc"):
            o = own[c][k]
            if o is not None and o <= T:
                s[c][k] = o
                continue
            t, note = pool_time(T, k, r)
            s[c][k] = t
            if t is None:
                notes["%s %s" % (c.upper(), k.upper())] = note
    return s, notes


def bottom(rows):
    proved = sum(1 for c in CASES9 for t in ("rd", "pc") if rows[c].get(t) is not None)
    total = sum(max(rows[c]["rd"], rows[c]["pc"]) if rows[c].get("rd") is not None and rows[c].get("pc") is not None
                else LIMIT for c in CASES9)
    return proved, total


def saved_check(cell):
    p = CHECKS / ("%s.json" % cell)
    return json.loads(p.read_text()) if p.is_file() else None


def c_credits(d, T, bh):
    """aw_pair.c_credits: a schedule-C cell counts only with a saved server-checked VALID verdict."""
    out, notes, any_cell = {}, [], False
    for c in CASES9:
        out[c] = {}
        need = [t for t in ("rd", "pc") if bh[c][t] is None or bh[c][t] > T]
        cell = SP.c_cell_id(d, c, T, 1)
        rec = load(cell) if need else None
        any_cell = any_cell or rec is not None
        ok = False
        if need:
            if rec is None:
                notes.append("%s: not run" % cell)
            else:
                v = saved_check(cell)
                ok = bool(v) and v.get("valid") is True and not v.get("local_only")
                if not ok:
                    notes.append("%s: %s" % (cell, "no saved server check (s2_show.py check --ssh-host H --save)"
                                             if not v else "INVALID (%s)" % "; ".join(v.get("problems") or [])[:200]))
                else:
                    cr = rec.get("credits") or {}
                    notes.append("%s: end %s; credits %s" % (cell, (rec.get("end") or {}).get("reason") or
                                                             (rec.get("l") or {}).get("reason"),
                                                             {t: x.get("how") for t, x in cr.items() if x.get("credited")}))
        for t in ("rd", "pc"):
            if t not in need:
                out[c][t] = bh[c][t]
                continue
            x = ((rec or {}).get("credits") or {}).get(t) or {}
            out[c][t] = round(x["case_s"], 3) if ok and x.get("credited") and x["case_s"] <= LIMIT else None
    return out, notes, any_cell


def table(d, by):
    """aw_pair.table: BH alone | BH-S T = 450 | BH-S T = 600 | BH-S+ (C, T = 600) [| BH-S+ (C, T = 450)]."""
    lst = STAGE / "pools" / ("d%d-p2list.json" % d)
    if not lst.is_file():
        return "draw %d: not gathered (s2_gather.py gather --draw %d)\n" % (d, d)
    bh = {c: {"rd": v["rd"], "pc": v["pc"]} for c, v in json.loads(lst.read_text())["bh_alone"].items()}
    cols = [("BH alone", bh, [])]
    for T in (450, 600):
        s_, notes = bhs_credits(d, T, bh, by)
        miss = [SP.bhs_id(d, T, c) for c in CASES9 if any(bh[c][k] is None or bh[c][k] > T for k in ("rd", "pc"))
                and not (by.get(SP.bhs_id(d, T, c), {}).get("state") == "ended"
                         and by.get(SP.bhs_id(d, T, c), {}).get("valid"))]
        cols.append(("BH-S T = %d%s" % (T, " (INCOMPLETE: %d runs)" % len(miss) if miss else ""), s_,
                     ["BH-S T = %d open: %s" % (T, "; ".join("%s (%s)" % kv for kv in notes.items()))] if notes else []))
    for T in (600, 450):
        s_, notes, any_cell = c_credits(d, T, bh)
        if T == 600 or any_cell:
            cols.append(("BH-S+ (C, T = %d)" % T, s_, notes))
    fmt = lambda x: "—" if x is None else "{:,.0f}".format(x)
    lines = ["### Draw %d (all-8)" % d, "", "| Case | Prop. | " + " | ".join(n for n, _, _ in cols) + " |",
             "|---|---|" + "---|" * len(cols)]
    for c in CASES9:
        for t in ("rd", "pc"):
            cells = []
            for _, rows, _ in cols:
                v = rows[c].get(t)
                cells.append(("**%s**" if bh[c][t] is None and v is not None else "%s") % fmt(v))
            lines.append("| %s | %s | %s |" % (c.upper(), t.upper(), " | ".join(cells)))
    b = [bottom(rows) for _, rows, _ in cols]
    lines.append("| **Proved (of 18)** | | %s |" % " | ".join("%d" % x[0] for x in b))
    lines.append("| **Total time of the nine instructions (s)** | | %s |" % " | ".join(fmt(x[1]) for x in b))
    lines.append("")
    for name, _, notes in cols:
        for n_ in notes:
            lines.append("- %s — %s" % (name, n_))
    return "\n".join(lines) + "\n"


def cells(rehearsal):
    base = STAGE / "p2" / ("rehearsal/cells" if rehearsal else "cells")
    return sorted(x.name for x in base.iterdir() if (x / "cell.json").is_file()) if base.is_dir() else []


def main(argv=None):
    a = list(sys.argv[1:] if argv is None else argv)
    if not a or a[0] not in ("status", "check", "bhs-check", "table", "turns"):
        print(__doc__)
        return 2
    host = a[a.index("--ssh-host") + 1] if "--ssh-host" in a[:-1] else None
    draws = [int(a[i + 1]) for i, x in enumerate(a[:-1]) if x == "--draw"]
    bad = [d for d in draws if d in SP.VOID_DRAWS or d not in SP.DRAWS]
    if bad:
        print("refused: draw(s) %s void or not a stage-1 draw; stage-2 draws are %s" % (bad, SP.DRAWS))
        return 2
    if a[0] == "check":
        rc = 0
        for cell in [x for x in a[1:] if not x.startswith("--") and x != host]:
            v = check(cell, host, "--a8-audit" in a)
            if "--json" in a:
                print(json.dumps(v, indent=1, sort_keys=True, default=str))
            print(verdict_line(v))
            if "--save" in a and host and v.get("valid") is not None:
                CHECKS.mkdir(exist_ok=True)
                (CHECKS / ("%s.json" % cell)).write_text(json.dumps(v, indent=1, sort_keys=True, default=str) + "\n")
            rc = rc or (0 if v.get("valid") else 1)
        return rc
    if a[0] == "bhs-check":
        if not host:
            print("bhs-check needs --ssh-host (the session checks run on the server)")
            return 2
        doc = bhs_collect(host)
        rc = 0
        for r in doc["runs"]:
            if draws and r.get("draw") not in draws and not any(r["id"].startswith("S-d%d-" % d) for d in draws):
                continue
            if "--a8-audit" in a and r.get("valid"):      # stage-1's audit on the session's run directory
                a8 = run_a8_audit(host, "%s/runs/%s" % (SP.SERVER_BHS, r["id"]))
                r["a8_audit"] = a8
                if a8.get("ran") and not a8.get("ok"):
                    r["valid"] = False
                    r.setdefault("notes", []).append("stage-1 a8_audit not ok: %s" % json.dumps(a8)[:600])
            word = {True: "VALID", False: "INVALID", None: "NOT ENDED"}[r.get("valid")]
            print("%s: %s %s%s" % (r["id"], r.get("state"), word,
                                   "" if r.get("valid") is not False else " problems: " + "; ".join(r.get("notes"))))
            rc = rc or (0 if r.get("valid") else 1)
        if "--save" in a:
            (STAGE / "bhs").mkdir(exist_ok=True)
            (STAGE / "bhs" / "collect.json").write_text(json.dumps(doc, indent=1, sort_keys=True) + "\n")
        return rc
    if a[0] == "table":
        by = bhs_runs(a[a.index("--from") + 1] if "--from" in a[:-1] else None)
        for d in draws or SP.DRAWS[:3]:
            print(table(d, by))
        return 0
    if a[0] == "turns":
        names = [x for x in a[1:] if not x.startswith("--")] or cells("--rehearsal" in a)
        print(json.dumps(turns_report(names), indent=1, sort_keys=True, default=str))
        return 0
    for c in cells("--rehearsal" in a):
        r = row(c)
        if host and r["state"] == "ended":
            v = check(c, host)
            r["valid"], r["problems"] = v["valid"], v["problems"]
        print(json.dumps(r, sort_keys=True, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
