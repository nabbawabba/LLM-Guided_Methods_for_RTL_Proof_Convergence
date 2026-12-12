#!/usr/bin/env python3
"""Paper tables for the SERV part (stdlib only; called by make_tables.py).

Six tables, one file each under tables/, every one with a Notes block:

  rq3-m2-vs-bh.md       helper outcomes of the global helper loop (draws 22-24) and the fork units
  rq3-m3-vs-bh-time.md  M3 against BH per property and draw, clock time and work time
  rq5-replay.md         stage 5: BGE helper replay (necessity, sufficiency, transfer)
  rq5-m1-rounds.md      M1 at helper-round cap 2 and cap 4 (re-derived from the December 2 cell reports)
  rq4-cut.md            BC and M1 at Cut 1 (stage 4) and Cut 2 (December 2 cells), with contract times
  rq6-pool-cost.md      BH-S pool re-proof cost, PC-alignment facts in the pools, BH-S+ BGE first rounds

Every record is read as JSON or text; nothing from the experiment trees is imported or executed.
A missing or malformed required record raises RecordError (make_tables exits 2).
"""

import calendar
import decimal
import glob
import json
import os
import re
import statistics
import time

CLOCK_LIMIT = 1800.0
INSTRUCTIONS = ["add", "xori", "srai", "jalr", "sw", "bge", "andi", "sb", "slt"]
PROPS = ["rd", "pc"]
DASH = "—"
RQ3_DRAWS = [22, 23, 24]
MARGIN = 300.0
PAPER_TABLES = ("rq3-m2-vs-bh", "rq3-m3-vs-bh-time", "rq5-replay", "rq5-m1-rounds", "rq4-cut", "rq6-pool-cost")


class RecordError(Exception):
    pass


def fmt_sec(x):
    if x is None:
        return DASH
    return "{:,}".format(int(float(x) + 0.5))


def fmt1(x):
    return "{:,.1f}".format(x)


def fmt1h(x):
    """One decimal, half up, from the value's shortest repr (the value is rounded once)."""
    return "{:,}".format(decimal.Decimal(repr(float(x))).quantize(decimal.Decimal("0.1"),
                                                                   rounding=decimal.ROUND_HALF_UP))


def run_dir(n_root, pattern, record_run_dir, what):
    """The copied run directory server-runs/<run> matching `pattern`; only the last path component of the
    collected record's run_dir is compared (the stored prefix is a site path)."""
    g = glob.glob(os.path.join(n_root, "server-runs", pattern))
    if len(g) != 1:
        raise RecordError("%s: %d copied run directories match %s" % (what, len(g), pattern))
    if str(record_run_dir).rstrip("/").split("/")[-1] != os.path.basename(g[0]):
        raise RecordError("%s: collected run_dir does not end with %s" % (what, os.path.basename(g[0])))
    return g[0]


def _jsonl(path):
    if not os.path.isfile(path):
        raise RecordError("missing record: %s" % path)
    with open(path) as f:
        return [json.loads(l) for l in f if l.strip()]


def _first_mark(rows, mark, last=False):
    ms = [e for e in rows if e.get("event") == "cf_mark" and "index" not in e and e.get("mark") == mark]
    if not ms:
        return None
    return ms[-1] if last else ms[0]


def session_start(mpath):
    """BH-S session start = manifest created_utc + queue_seconds (stage-2 protocol)."""
    m = load_json(mpath)
    st = m["created_utc"].replace("Z", "").replace("+00:00", "")
    base, _, frac = st.partition(".")
    return calendar.timegm(time.strptime(base, "%Y-%m-%dT%H:%M:%S")) + (float("0." + frac) if frac else 0.0) \
        + float(m.get("queue_seconds") or 0.0)


def fmt2(x):
    return "{:,.2f}".format(x)


def load_json(path):
    if not os.path.isfile(path):
        raise RecordError("missing record: %s" % path)
    try:
        with open(path) as f:
            return json.load(f)
    except ValueError as e:
        raise RecordError("malformed JSON in %s: %s" % (path, e))


def dec3_report(w_root):
    """The December 3 report, read as text for two cross-checks (its Tables 4 and 6). In the workspace it is
    report-2026-12-03/REPORT.md next to the records; in the repository (records root = experiments/) it is
    report/REPORT.md."""
    for c in (os.path.join(w_root, "report-2026-12-03", "REPORT.md"),
              os.path.join(os.path.dirname(os.path.abspath(w_root)), "report", "REPORT.md")):
        if os.path.isfile(c):
            return c
    raise RecordError("the December 3 report (REPORT.md) is not found next to %s" % w_root)


def load_json_after_brace(path):
    """Call outputs (calls/NNN-*.out) may carry text before the JSON object."""
    if not os.path.isfile(path):
        raise RecordError("missing record: %s" % path)
    with open(path) as f:
        text = f.read()
    i = text.find("{")
    if i < 0:
        raise RecordError("no JSON object in %s" % path)
    try:
        return json.loads(text[i:])
    except ValueError as e:
        raise RecordError("malformed JSON in %s: %s" % (path, e))


def need(obj, key, where):
    if not isinstance(obj, dict) or key not in obj:
        raise RecordError("%s: missing key %r" % (where, key))
    return obj[key]


def median(xs):
    return statistics.median(xs) if xs else None


# ============================================================ 1. RQ3 M2 against BH: helper outcomes

def global_cell_dir(n_root, ins, d):
    return os.path.join(n_root, "stage-1/tools-global/roots/%s-%d/client/cells/a8-g-%s-%d" % (ins, d, ins, d))


def _gate_admission(cdir, child):
    """{candidate id: (verdict, reason)} from the batch's gate output; {} if the batch had no gate call."""
    pat = "*-child-gate.out" if child else "*-gate.out"
    files = [f for f in sorted(glob.glob(os.path.join(cdir, "calls", pat)))
             if child or "-child-gate" not in os.path.basename(f)]
    out = {}
    for f in files:
        g = load_json_after_brace(f)
        for c in (g.get("admission") or {}).get("candidates") or []:
            out[c.get("id")] = (c.get("verdict"), c.get("reason"))
    return out


def _proof_time(cdir, cell, prefix, cid, where):
    """(Jasper-reported seconds, call wall seconds including queue) of one direct helper proof."""
    key = "%sh-proof-%s" % (prefix, cid)
    st = need(need(cell, "stages", where), key, where)
    wall = need(need(st, "call", where + ":" + key), "elapsed_seconds_including_queue", where + ":" + key)
    files = glob.glob(os.path.join(cdir, "calls", "*-%s.out" % key))
    files = [f for f in files if os.path.basename(f).split("-", 1)[1] == key + ".out"]
    if len(files) != 1:
        raise RecordError("%s: expected one call output for %s, found %d" % (where, key, len(files)))
    out = load_json_after_brace(files[0])
    times = [float(e["time"]) for e in out.get("native_events") or []
             if e.get("query_kind") == "global_helper" and e.get("time") not in (None, "")]
    if not times:
        raise RecordError("%s: no native helper event time in %s" % (where, files[0]))
    return max(times), float(wall)


def collect_m2_helpers(n_root, p2lists, cf):
    units = []
    for d in RQ3_DRAWS:
        for ins in INSTRUCTIONS:
            cdir = global_cell_dir(n_root, ins, d)
            where = os.path.join(cdir, "cell.json")
            cell = load_json(where)
            b2 = need(cell, "b2", where)
            u = {"unit": "%s-%d" % (ins, d), "ins": ins, "draw": d, "proposed": 0, "proved": 0, "pending": 0,
                 "other": [], "proof_times": [], "batches": 0}
            for bname, prefix in (("batch1", ""), ("child", "child-")):
                b = b2.get(bname)
                if not b:
                    continue
                u["batches"] += 1
                direct = need(b, "direct", where + ":b2." + bname)
                cands = need(b, "candidates", where + ":b2." + bname)
                gate = None
                for cid in cands:
                    if cid not in direct:
                        raise RecordError("%s: b2.%s.direct has no entry for %s" % (where, bname, cid))
                    v = direct[cid]
                    u["proposed"] += 1
                    if v == "proved_global":
                        u["proved"] += 1
                        jt, wall = _proof_time(cdir, cell, prefix, cid, where)
                        u["proof_times"].append({"id": cid, "jasper_s": jt, "wall_s": wall})
                    elif v == "pending_global":
                        u["pending"] += 1
                    else:
                        if gate is None:
                            gate = _gate_admission(cdir, bname == "child")
                        verdict, reason = gate.get(cid, (None, None))
                        u["other"].append({"id": cid, "direct": v, "gate_verdict": verdict, "gate_reason": reason,
                                           "batch": bname})
            pair = need(cell, "pair", where)
            cls = need(pair, "classification", where + ":pair")
            if cls == "paired_conditional":
                u["fork"] = _fork_info(pair, p2lists[d], ins, where, cf, d)
            elif cls != "identical_downstream":
                raise RecordError("%s: unknown pair.classification %r" % (where, cls))
            units.append(u)
    return units


def _time_kind(stage):
    if stage == "p0":
        return "call end (shared stage before the fork)"
    return "branch time (shared prefix + branch elapsed, call end)"


def _fork_info(pair, p2, ins, where, cf, d):
    arms = need(pair, "arms", where + ":pair")
    info = {"fork_t": need(pair, "fork_t", where + ":pair"), "arms": {}}
    bh_how = (p2.get("bh_alone") or {}).get(ins, {}).get("how") or {}
    for arm in ("bh", "m2"):
        a = need(arms, arm, where + ":pair.arms")
        cr = need(a, "credited", where + ":pair.arms." + arm)
        per = {}
        for p in PROPS:
            c = cr.get(p)
            if c is None:
                per[p] = None
                continue
            t, stage = float(need(c, "t", where)), need(c, "stage", where)
            ent = {"t": t, "stage": stage, "kind": _time_kind(stage)}
            if arm == "bh" and "determination stamp" in str(bh_how.get(p, "")):
                ent["stamp"] = float(p2["bh_alone"][ins][p])
            elif stage.startswith("cfinal"):
                if (arm, d, ins, p) not in cf:
                    raise RecordError("%s: conditional final of %s %s without a stamp" % (where, arm, p))
                ent["stamp"] = cf[(arm, d, ins, p)]["stamp"]  # report rule for conditional finals
            per[p] = ent if t <= CLOCK_LIMIT else None
        info["arms"][arm] = per
    return info


def render_m2_helpers(units, cfnote):
    by = {(u["ins"], u["draw"]): u for u in units}
    lines = ["**Helper outcomes of the global helper loop, draws 22 / 23 / 24** (shared by BH and M2; each cell: "
             "proposed / proved on the full design within 60 s / pending at 60 s / other)", "",
             "| Case | Draw 22 | Draw 23 | Draw 24 |", "|---|---|---|---|"]
    tot = {"proposed": 0, "proved": 0, "pending": 0, "other": 0}
    for ins in INSTRUCTIONS:
        cells = []
        for d in RQ3_DRAWS:
            u = by[(ins, d)]
            cells.append("%d / %d / %d / %d" % (u["proposed"], u["proved"], u["pending"], len(u["other"])))
            for k in ("proposed", "proved", "pending"):
                tot[k] += u[k]
            tot["other"] += len(u["other"])
        lines.append("| %s | %s |" % (ins.upper(), " | ".join(cells)))
    lines.append("| **All 27 units** | %d / %d / %d / %d | | |" % (tot["proposed"], tot["proved"], tot["pending"],
                                                                  tot["other"]))
    jt = [x["jasper_s"] for u in units for x in u["proof_times"]]
    wt = [x["wall_s"] for u in units for x in u["proof_times"]]
    lines += ["", "**Proof time of the %d proved helpers** (each proved alone on the full design, 60 s limit, "
              "8 engine jobs)" % len(jt), "",
              "| Measure | Median (s) | Max (s) |", "|---|---|---|",
              "| Jasper-reported proof time | %s | %s |" % (fmt2(median(jt)), fmt2(max(jt))),
              "| Call wall time, queue included | %s | %s |" % (fmt1(median(wt)), fmt1(max(wt)))]
    lines += ["", "**Other outcomes**", "", "| Unit | Helper | Outcome | Gate record |", "|---|---|---|---|"]
    for u in units:
        for o in u["other"]:
            lines.append("| %s | `%s` | %s | %s: %s |" % (u["unit"], o["id"], "not proved (no direct result)"
                                                          if o["direct"] is None else o["direct"],
                                                          o["gate_verdict"], o["gate_reason"]))
    forks = [u for u in units if "fork" in u]
    lines += ["", "**Units where the routes of BH and M2 fork** (a helper pending at 60 s; BH proves it on the full "
              "design, M2 under the contract on the cut; seconds on the case clock)", "",
              "| Unit | Fork at (s) | BH RD | BH PC | M2 RD | M2 PC |", "|---|---|---|---|---|---|"]

    def cell(e):
        if e is None:
            return DASH
        s = "%s (%s)" % (fmt1(e["t"]), e["stage"])
        if "stamp" in e:
            s += "; stamp %s" % fmt1(e["stamp"])
        return s
    for u in forks:
        f = u["fork"]
        lines.append("| %s | %s | %s | %s | %s | %s |" % (u["unit"], fmt1(f["fork_t"]), cell(f["arms"]["bh"]["rd"]),
                                                          cell(f["arms"]["bh"]["pc"]), cell(f["arms"]["m2"]["rd"]),
                                                          cell(f["arms"]["m2"]["pc"])))
    lines += ["", "Notes.", "",
              "- Sources: `stage-1/tools-global/roots/<case>-<d>/client/cells/a8-g-<case>-<d>/cell.json` "
              "(`b2.batch1`, `b2.child`: candidates and `direct` result per candidate; `pair`), the call outputs "
              "`calls/*-h-proof-<id>.out` and `calls/*-child-h-proof-<id>.out` (`native_events[].time`, Jasper's own "
              "seconds), `stages['h-proof-<id>'].call.elapsed_seconds_including_queue` (call wall), and the gate "
              "outputs `calls/*-gate.out` / `*-child-gate.out` (`admission.candidates[]`).",
              "- Proposed = candidates the model returned in round 1 and the child round (two rounds at most). Proved "
              "= `proved_global`; pending = `pending_global` at the 60 s limit. Other = a candidate with no direct "
              "result (`null`): the gate record says why.",
              "- Fork units: times from `pair.arms.<bh|m2>.credited` (the stage named in brackets). `p0` is the shared "
              "stage before the fork, its time is the call end. Other stages after a fork are branch times: the "
              "shared prefix plus the branch's own elapsed time, at the call end. \"stamp\" = the determination stamp "
              "of the final: for a BH final (`final-bh`, `final-shared`) from `stage-2/pools/d<d>-p2list.json` "
              "(`bh_alone`), for a conditional final (`cfinal-bh`, `cfinal-m2`) by the rule below; the report's tables "
              "use the stamp. \"%s\" = nothing credited." % DASH] + cfnote(RQ3_DRAWS, ("bh", "m2"))
    return "\n".join(lines) + "\n"


def m2_keys(units):
    jt = [x["jasper_s"] for u in units for x in u["proof_times"]]
    wt = [x["wall_s"] for u in units for x in u["proof_times"]]
    return {
        "m2h_candidates": sum(u["proposed"] for u in units),
        "m2h_proved": sum(u["proved"] for u in units),
        "m2h_pending": sum(u["pending"] for u in units),
        "m2h_other": sum(len(u["other"]) for u in units),
        "m2h_proof_jasper_median_s": fmt2(median(jt)),
        "m2h_proof_jasper_max_s": fmt2(max(jt)),
        "m2h_proof_wall_median_s": fmt1(median(wt)),
        "m2h_proof_wall_max_s": fmt1(max(wt)),
        "m2h_fork_units": ", ".join(u["unit"] for u in units if "fork" in u),
        "m2h_fork_count": sum(1 for u in units if "fork" in u),
    }


# ============================================================ 2. RQ3 M3 against BH: clock and work time

def contract_session(n_root, ins, d):
    path = os.path.join(n_root, "stage-1/con/runs/a8-c-%s-%d/result.json" % (ins, d))
    r = load_json(path)
    t = need(r, "timing", path)
    v = need(t, "elapsed_seconds", path + ":timing")
    if not isinstance(v, (int, float)) or isinstance(v, bool):
        raise RecordError("%s: timing.elapsed_seconds not a number" % path)
    return float(v)


def classify(bh, m3):
    if bh is None and m3 is None:
        return "neither"
    if bh is None:
        return "M3 only"
    if m3 is None:
        return "BH only"
    diff = m3 - bh
    if diff < -MARGIN:
        return "faster"
    if diff > MARGIN:
        return "slower"
    return "within"


CLASS_CODE = {"faster": "F", "within": "=", "slower": "S", "BH only": "BH", "M3 only": "M3", "neither": DASH}


def collect_m3_time(n_root, rq1):
    rows = {}
    for ins in INSTRUCTIONS:
        for d in RQ3_DRAWS:
            con = contract_session(n_root, ins, d)
            for p in PROPS:
                bh = rq1["BH"][d][ins][p]
                m3 = rq1["M3"][d][ins][p]
                work = None if m3 is None else m3 + con
                rows[(ins, p, d)] = {"bh": bh, "m3": m3, "con": con, "work": work,
                                     "clock": classify(bh, m3), "work_cls": classify(bh, work)}
    return rows


def m3_counts(rows):
    out = {}
    for p in PROPS:
        c = {"both": 0}
        for kind in ("clock", "work_cls"):
            for k in ("faster", "within", "slower"):
                c["%s_%s" % (kind, k)] = 0
        c["bh_only"] = c["m3_only"] = c["neither"] = 0
        for (ins, pp, d), r in rows.items():
            if pp != p:
                continue
            if r["clock"] in ("faster", "within", "slower"):
                c["both"] += 1
                c["clock_" + r["clock"]] += 1
                c["work_cls_" + r["work_cls"]] += 1
            elif r["clock"] == "BH only":
                c["bh_only"] += 1
            elif r["clock"] == "M3 only":
                c["m3_only"] += 1
            else:
                c["neither"] += 1
        out[p] = c
    return out


def render_m3_time(rows, cfnote):
    lines = ["**M3 against BH per property and draw** (draws 22 / 23 / 24; seconds on the case clock; "
             "\"%s\" = not proved in 1,800 s; class: F = M3 earlier by more than 300 s, = = within 300 s, "
             "S = M3 later by more than 300 s, BH / M3 = only that method proves)" % DASH, "",
             "| Case | Prop. | BH | M3, clock time | Contract session | M3, work time | Class, clock | Class, work |",
             "|---|---|---|---|---|---|---|---|"]
    for ins in INSTRUCTIONS:
        for p in PROPS:
            r = [rows[(ins, p, d)] for d in RQ3_DRAWS]
            lines.append("| %s | %s | %s | %s | %s | %s | %s | %s |" % (
                ins.upper(), p.upper(),
                " / ".join(fmt_sec(x["bh"]) for x in r), " / ".join(fmt_sec(x["m3"]) for x in r),
                " / ".join(fmt_sec(x["con"]) for x in r), " / ".join(fmt_sec(x["work"]) for x in r),
                " / ".join(CLASS_CODE[x["clock"]] for x in r), " / ".join(CLASS_CODE[x["work_cls"]] for x in r)))
    c = m3_counts(rows)
    lines += ["", "**Counts over the three draws (27 per property)**", "",
              "| Prop. | Both prove | Clock: F / = / S | Work: F / = / S | BH only | M3 only | Neither |",
              "|---|---|---|---|---|---|---|"]
    for p in PROPS:
        x = c[p]
        lines.append("| %s | %d | %d / %d / %d | %d / %d / %d | %d | %d | %d |" % (
            p.upper(), x["both"], x["clock_faster"], x["clock_within"], x["clock_slower"], x["work_cls_faster"],
            x["work_cls_within"], x["work_cls_slower"], x["bh_only"], x["m3_only"], x["neither"]))
    cons = sorted(set(round(r["con"], 6) for r in rows.values()))
    bh_only = sorted(set("%s %s draw %d" % (i.upper(), p.upper(), d) for (i, p, d), r in rows.items()
                         if r["clock"] == "BH only"))
    m3_only = sorted(set("%s %s draw %d" % (i.upper(), p.upper(), d) for (i, p, d), r in rows.items()
                         if r["clock"] == "M3 only"))
    lines += ["", "Notes.", "",
              "- BH: `stage-2/pools/d<d>-p2list.json` (`bh_alone`), M3: `stage-1/m2c/cells/a8-m2c-<case>-<d>/audit.json` "
              "(`recomputed.credit`), the same values as Table 1. Contract session: "
              "`stage-1/con/runs/a8-c-<case>-<d>/result.json`, `timing.elapsed_seconds` (start of the contract "
              "learner's first step to the end of its last step; %s–%s s here)." % (fmt1(cons[0]), fmt1(cons[-1])),
              "- Work time added = M3 clock time + the length of the contract session, the definition of "
              "report-2026-12-03, section 1: M3 runs two tool sessions at once while the contract is learned, so "
              "the sum estimates a resource-equal sequential version. It is an estimate and is not limited to "
              "1,800 s; only clock time is credited.",
              "- Classes compare M3 with BH where both prove (difference = M3 minus BH, margin 300 s, strict). "
              "BH only: %s. M3 only: %s." % (", ".join(bh_only) or "none", ", ".join(m3_only) or "none")]
    lines += cfnote(RQ3_DRAWS, ("bh",))
    lines.append("- M3's own credit is unchanged by that rule: `recomputed.credit` takes the earliest of the prefix, "
                 "learner and cut-final `on_determined` stamps, none of them a conditional final.")
    return "\n".join(lines) + "\n"


def m3_keys(rows):
    c = m3_counts(rows)
    keys = {}
    for p in PROPS:
        x = c[p]
        keys["m3t_%s_both" % p] = x["both"]
        keys["m3t_%s_clock_fws" % p] = "%d / %d / %d" % (x["clock_faster"], x["clock_within"], x["clock_slower"])
        keys["m3t_%s_work_fws" % p] = "%d / %d / %d" % (x["work_cls_faster"], x["work_cls_within"],
                                                       x["work_cls_slower"])
        keys["m3t_%s_bh_only" % p] = x["bh_only"]
        keys["m3t_%s_m3_only" % p] = x["m3_only"]
    cons = [r["con"] for r in rows.values()]
    keys["m3t_con_min_s"] = fmt_sec(min(cons))
    keys["m3t_con_max_s"] = fmt_sec(max(cons))
    return keys


# ============================================================ 3. RQ5 stage-5 replay

S5_NEC = ["B-35-all", "B-35-wo1", "B-35-wo2", "B-35-wo3", "B-35-wo4", "B-35-wo5", "B-35-wo6"]
S5_TRANSFER_UNITS = [31, 32, 33, 34, 22, 23, 24]
S5_HELPERS = ("h_decode_and_pc_tracking", "h_pc_word_aligned")


def _walk_cands(o):
    if isinstance(o, dict):
        if "candidate_id" in o and "expression" in o:
            yield o
        for v in o.values():
            for x in _walk_cands(v):
                yield x
    elif isinstance(o, list):
        for v in o:
            for x in _walk_cands(v):
                yield x


def bge35_expressions(n_root):
    path = os.path.join(n_root, "stage-3/tools-global/q/roots/bge-35/client/cells/a8q-g-bge-35/final-shared.json")
    found = {}
    for c in _walk_cands(load_json(path)):
        prev = found.setdefault(c["candidate_id"], c["expression"])
        if prev != c["expression"]:
            raise RecordError("%s: two expressions for %s" % (path, c["candidate_id"]))
    for h in S5_HELPERS:
        if h not in found:
            raise RecordError("%s: no expression for %s" % (path, h))
    return found, path


def _s5_run(audits, rid, path):
    a = need(audits, rid, path + ":audits")
    if a.get("valid") is not True:
        raise RecordError("%s: run %s is not valid" % (path, rid))
    rb = need(need(a, "width", path + ":" + rid), "readback", path + ":" + rid)
    for at in ("at=start", "at=end"):
        if str(need(rb, at, path + ":" + rid).get("max_jobs")) != "8":
            raise RecordError("%s: run %s width readback %s is not 8" % (path, rid, at))
    res = need(a, "result", path + ":" + rid)
    out = {"set": a.get("set"), "planned": list(need(a, "planned_helpers", path + ":" + rid)),
           "helpers_not": list(a.get("helpers_not") or [])}
    for p in ("RD", "PC"):
        r = need(res, p, path + ":" + rid + ".result")
        proved = need(r, "proved", path + ":" + rid + ".result." + p)
        if not isinstance(proved, bool):
            raise RecordError("%s: %s.result.%s.proved is not a boolean" % (path, rid, p))
        out[p] = float(need(r, "session_s", path)) if proved else None
        out[p + "_final"] = float(r["final_s"]) if proved and r.get("final_s") is not None else None
    return out


TARGETS = {"RD": "o_rd_wdata_match", "PC": "o_pc_wdata_match"}


def _s5_raw(n_root, audits, rid, run, path):
    """Session seconds of each proved property from the run's events (millisecond stamps), checked against the
    stage tool's value stored to 0.01 s. Returns [(prop, stored, raw)]."""
    rdir = run_dir(n_root, "*-stage5-s5-%s-*" % rid, audits[rid].get("run_dir"), rid)
    rows = _jsonl(os.path.join(rdir, "events.jsonl"))
    ss = _first_mark(rows, "script_start")
    out = []
    for p in ("RD", "PC"):
        if run[p] is None:
            continue
        de = [e for e in rows if e.get("event") == "cf_determined" and TARGETS[p] in str(e.get("property", ""))]
        if ss is None or not de or de[0].get("status") != "proven":
            raise RecordError("%s %s: proved without a determination stamp in events.jsonl" % (rid, p))
        raw = (decimal.Decimal(str(de[0]["epoch_ms"])) - decimal.Decimal(str(ss["epoch_ms"]))) / 1000
        if abs(float(raw) - run[p]) > 0.0051:
            raise RecordError("%s %s: events give %s, %s stores %s" % (rid, p, raw, path, run[p]))
        out.append((p, run[p], float(raw)))
    return out


def collect_replay(n_root):
    path = os.path.join(n_root, "stage-5/checks/s5-results.json")
    s5 = load_json(path)
    audits = need(s5, "audits", path)
    runs = {rid: _s5_run(audits, rid, path) for rid in sorted(audits)}
    rounding = []
    for rid in sorted(runs):
        for p, stored, raw in _s5_raw(n_root, audits, rid, runs[rid], path):
            if fmt1h(raw) != fmt1(stored):
                rounding.append("%s %s: %s s (stored %.2f, which would show %s)" % (rid, p, fmt1h(raw), stored,
                                                                                    fmt1(stored)))
            runs[rid][p] = raw
    for rid in S5_NEC + ["C-35-nec"]:
        if rid not in runs:
            raise RecordError("%s: run %s missing" % (path, rid))
    for u in S5_TRANSFER_UNITS:
        pre = "A" if u >= 31 else "D"
        for rid in ("%s-%d-own" % (pre, u), "%s-%d-align" % (pre, u), "E-%d" % u):
            if rid not in runs:
                raise RecordError("%s: run %s missing" % (path, rid))
    exprs, epath = bge35_expressions(n_root)
    return {"runs": runs, "n": len(runs), "expr": exprs, "expr_path": epath, "C": s5.get("C"), "rounding": rounding}


def _rp(v):
    return "not proved in 300 s" if v is None else fmt1h(v)


def render_replay(rep):
    runs = rep["runs"]
    lines = ["**Stage 5. BGE replay on the all-8 draws** (no model call; full design, 8 engine jobs; one Jasper "
             "session per run; seconds of the session from its start)", "",
             "**(i) Necessity: the successful draw (bge-35), all six helpers and each one left out**", "",
             "| Run | Helper set | RD | PC |", "|---|---|---|---|"]
    for rid in S5_NEC:
        r = runs[rid]
        lines.append("| %s | %s | %s | %s |" % (rid, r["set"], _rp(r["RD"]), _rp(r["PC"])))
    c = runs["C-35-nec"]
    lines += ["", "**(ii) Sufficiency: the two necessary helpers alone**", "", "| Run | Helper set | RD | PC |",
              "|---|---|---|---|", "| C-35-nec | %s | %s | %s |" % (", ".join("`%s`" % h for h in c["planned"]),
                                                                    _rp(c["RD"]), _rp(c["PC"]))]
    lines += ["", "**(iii) Transfer: each failed unit's own helpers, plus the alignment helper, plus both necessary "
              "helpers** (RD / PC)", "",
              "| Unit | Own helpers | Own only | + `h_pc_word_aligned` | + both necessary helpers |",
              "|---|---|---|---|---|"]
    for u in S5_TRANSFER_UNITS:
        pre = "A" if u >= 31 else "D"
        own, al, e = runs["%s-%d-own" % (pre, u)], runs["%s-%d-align" % (pre, u)], runs["E-%d" % u]
        lines.append("| bge-%d | %d | %s / %s | %s / %s | %s / %s |" % (
            u, len(own["planned"]), _rp(own["RD"]), _rp(own["PC"]), _rp(al["RD"]), _rp(al["PC"]), _rp(e["RD"]),
            _rp(e["PC"])))
    lines += ["", "Notes.", "",
              "- Source: `stage-5/checks/s5-results.json` (%d runs, all valid, width read back as 8 at the start and "
              "end of every session); protocol `stage-5/PROTOCOL.md`. Runs are one measurement each." % rep["n"],
              "- Seconds are session seconds: from the session's start mark (first `cf_mark` `script_start`) to the "
              "property's determination stamp (first `cf_determined` of the target), both in milliseconds in the run's "
              "`events.jsonl` (copied from the server to `server-runs/<run directory>`), rounded once, half up, to "
              "0.1 s. The stage tool stored them rounded to 0.01 s; rounding that stored value again would show a "
              "different tenth for: %s. " % ("; ".join(rep["rounding"]) or "none") +
              "Each helper of the set is first proved alone (60 s each, none assumed), then RD and PC are proved with "
              "the proved helpers assumed, with a 300 s limit; \"not proved in 300 s\" refers to that final proof. "
              "Final-proof seconds alone are in the JSON (`result.<RD|PC>.final_s`).",
              "- Own helpers: the helpers the unit certified (a helper left pending at a fork is not included). "
              "bge-31 to bge-34 are cap-4 units (RQ2), bge-22 to bge-24 the cap-2 units of the main table.",
              "- The set with both necessary helpers (runs E) was added after the leave-one-out (B) and the "
              "sufficiency run (C) were seen (protocol, addendum 2); it is a follow-up, not a registered reading.",
              "- The two necessary helpers, verbatim from bge-35's records "
              "(`stage-3/tools-global/q/roots/bge-35/client/cells/a8q-g-bge-35/final-shared.json`):"]
    for h in S5_HELPERS:
        lines.append("  - `%s`: `%s`" % (h, rep["expr"][h]))
    return "\n".join(lines) + "\n"


def replay_keys(rep):
    runs = rep["runs"]

    def both(r):
        return r["RD"] is not None and r["PC"] is not None
    nec = [runs[rid]["set"].replace("all but ", "") for rid in S5_NEC[1:]
           if not both(runs[rid])]
    keys = {"s5_runs": rep["n"], "s5_all_six_rd_s": _rp(runs["B-35-all"]["RD"]),
            "s5_all_six_pc_s": _rp(runs["B-35-all"]["PC"]),
            "s5_necessary": ", ".join(nec),
            "s5_nec_alone_rd_s": _rp(runs["C-35-nec"]["RD"]), "s5_nec_alone_pc_s": _rp(runs["C-35-nec"]["PC"])}
    n = len(S5_TRANSFER_UNITS)
    own = sum(both(runs["%s-%d-own" % ("A" if u >= 31 else "D", u)]) for u in S5_TRANSFER_UNITS)
    al = sum(both(runs["%s-%d-align" % ("A" if u >= 31 else "D", u)]) for u in S5_TRANSFER_UNITS)
    e = sum(both(runs["E-%d" % u]) for u in S5_TRANSFER_UNITS)
    es = [max(runs["E-%d" % u]["RD"], runs["E-%d" % u]["PC"]) for u in S5_TRANSFER_UNITS if both(runs["E-%d" % u])]
    al_rd = sum(runs["%s-%d-align" % ("A" if u >= 31 else "D", u)]["RD"] is not None for u in S5_TRANSFER_UNITS)
    keys["s5_transfer_align_rd"] = "%d of %d" % (al_rd, n)
    keys["s5_transfer_align_rd_and_both"] = "RD %d of %d, both %d of %d" % (al_rd, n, al, n)
    keys.update({"s5_transfer_own_both": "%d of %d" % (own, n), "s5_transfer_align_both": "%d of %d" % (al, n),
                 "s5_transfer_nec_both": "%d of %d" % (e, n),
                 "s5_transfer_nec_range_s": "%s–%s" % (fmt1h(min(es)), fmt1h(max(es))) if es else DASH})
    return keys


# ============================================================ 4. RQ5 M1 helper rounds, cap 2 and cap 4

M1_ROUNDS_CASES = ["add", "xori", "sw", "bge"]
# Table 4 of the December 3 report: draw 1 / draw 2 at cap 2 (Stage I / Stage O cells) and cap 4 (Stage W cells)
M1_ROUNDS_CELLS = {
    "cap2": {"add": ("stage-i/reports/ri-m1r-add-2.json", "stage-o/reports/ro-m1r-add-1.json"),
             "xori": ("stage-i/reports/ri-m1r-xori-1.json", "stage-o/reports/ro-m1r-xori-1.json"),
             "sw": ("stage-i/reports/ri-m1r-sw-1.json", "stage-o/reports/ro-m1r-sw-1.json"),
             "bge": ("stage-i/reports/ri-m1r-bge-1.json", "stage-o/reports/ro-m1r-bge-1.json")},
    "cap4": {ins: ("stage-w/reports/rw-m1r-%s-1.json" % ins, "stage-w/reports/rw-m1r-%s-2.json" % ins)
             for ins in M1_ROUNDS_CASES},
}


def m1_report(path):
    r = load_json(path)
    cr = need(r, "credit", path)
    out = {"cell": need(r, "cell", path)}
    for p in PROPS:
        c = need(cr, p, path + ":credit")
        if c.get("credited") is True:
            v = float(need(c, "offset_seconds", path + ":credit." + p))
            out[p] = v if v <= CLOCK_LIMIT else None
        elif c.get("credited") is False:
            out[p] = None
        else:
            raise RecordError("%s: credit.%s.credited is not a boolean" % (path, p))
    batches, helpers = 0, 0
    for rd in need(need(r, "server", path), "rounds", path + ":server"):
        h = rd.get("helper")
        if not h:
            continue
        batches += 1
        helpers += sum(1 for v in (h.get("proofs") or {}).values() if v.get("verdict") == "proved_local")
    fin = need(r, "final", path)
    out.update({"rounds": batches, "helpers": helpers,
                "final_start": fin.get("dispatch_offset") if fin.get("launched") else None,
                "final_reason": fin.get("reason"),
                "jobs": sorted(set(c.get("engine_jobs") for c in need(r, "native_calls_learning", path))),
                "width_problems": fin.get("width_problems") or []})
    if out["jobs"] != [8]:
        raise RecordError("%s: learning calls ran at engine jobs %r, not 8" % (path, out["jobs"]))
    if out["width_problems"]:
        raise RecordError("%s: final width problems %r" % (path, out["width_problems"]))
    return out


def collect_m1_rounds(w_root):
    base = os.path.join(w_root, "boundary-rfram-2026-12-01")
    data = {cap: {ins: [m1_report(os.path.join(base, rel)) for rel in M1_ROUNDS_CELLS[cap][ins]]
                  for ins in M1_ROUNDS_CASES} for cap in ("cap2", "cap4")}
    xcheck = crosscheck_table4(dec3_report(w_root), data)
    return {"data": data, "xcheck": xcheck}


def _m1_cells(data, ins, kind):
    out = []
    for cap in ("cap2", "cap4"):
        a, b = data[cap][ins]
        if kind in PROPS:
            out.append("%s / %s" % (fmt_sec(a[kind]), fmt_sec(b[kind])))
        elif kind == "rounds":
            out.append("%d / %d" % (a["rounds"], b["rounds"]))
        elif kind == "helpers":
            out.append("%d / %d" % (a["helpers"], b["helpers"]))
        else:
            out.append(" / ".join(fmt_sec(x["final_start"]) if x["final_start"] is not None else
                                  ("none (both settled in learning)" if x["final_reason"] ==
                                   "natural_completion_learning" else "none (%s)" % x["final_reason"])
                                  for x in (a, b)))
    return out


def crosscheck_table4(report_path, data):
    """Compare with the M1 columns of the December 3 report, Table 4 (read as text)."""
    if not os.path.isfile(report_path):
        return {"checked": False, "mismatch": ["report not found: %s" % report_path]}
    with open(report_path) as f:
        text = f.read()
    i = text.find("**Table 4. Helper-round cap 2 against cap 4**")
    j = text.find("**Proved (of 8)**", i)
    if i < 0 or j < 0:
        return {"checked": False, "mismatch": ["Table 4 not found"]}
    rows, cur = {}, None
    for line in text[i:j].splitlines():
        if not line.startswith("| ") or line.startswith("| Case") or line.startswith("|---"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) < 4:
            continue
        if cells[0]:
            cur = cells[0].lower()
        rows[(cur, cells[1])] = cells[2:4]
    names = {"RD": "rd", "PC": "pc", "Rounds taken": "rounds", "Helpers proved": "helpers"}
    mism = []
    for ins in M1_ROUNDS_CASES:
        for label, kind in names.items():
            want = rows.get((ins, label))
            if want is None:
                mism.append("%s %s: row missing in Table 4" % (ins, label))
                continue
            got = _m1_cells(data, ins, kind)
            for cap, w, g in zip(("cap 2", "cap 4"), want, got):
                w2 = re.sub(r"\*\*|\s*\([a-z]\)", "", w).strip()
                if kind == "final" and w2.startswith("(b)"):
                    continue
                if w2 != g:
                    mism.append("%s %s %s: report %r, records %r" % (ins.upper(), label, cap, w, g))
    return {"checked": True, "mismatch": mism}


def render_m1_rounds(m1):
    data = m1["data"]
    lines = ["**M1 with at most 2 and at most 4 helper rounds** (each cell: draw 1 / draw 2; seconds on the case "
             "clock; \"%s\" = not proved in 1,800 s)" % DASH, "",
             "| Case | Row | M1, cap 2 | M1, cap 4 |", "|---|---|---|---|"]
    for ins in M1_ROUNDS_CASES:
        first = True
        for label, kind in (("RD", "rd"), ("PC", "pc"), ("Rounds taken", "rounds"), ("Helpers proved", "helpers"),
                            ("Final proof starts", "final")):
            c = _m1_cells(data, ins, kind)
            lines.append("| %s | %s | %s | %s |" % (ins.upper() if first else "", label, c[0], c[1]))
            first = False
    cnt = {cap: [sum(1 for ins in M1_ROUNDS_CASES for p in PROPS if data[cap][ins][k][p] is not None)
                 for k in (0, 1)] for cap in ("cap2", "cap4")}
    lines.append("| **Proved (of 8)** | | %d / %d | %d / %d |" % (cnt["cap2"][0], cnt["cap2"][1], cnt["cap4"][0],
                                                                  cnt["cap4"][1]))
    cells = ", ".join("%s: %s" % (cap.replace("cap", "cap "), "; ".join(
        "%s %s" % (ins.upper(), " / ".join(x["cell"] for x in data[cap][ins])) for ins in M1_ROUNDS_CASES))
        for cap in ("cap2", "cap4"))
    xc = m1["xcheck"]
    lines += ["", "Notes.", "",
              "- Re-derived from the December 2 cell reports under `boundary-rfram-2026-12-01/stage-{i,o,w}/reports/` "
              "(the same cells as the M1 columns of report-2026-12-03, Table 4): %s." % cells,
              "- These runs were already at 8 engine jobs: every learning call of every cell reads `engine_jobs` 8 and "
              "no final reports a width problem (checked here). They were not rerun in the all-8 rerun.",
              "- Rounds taken = helper rounds the cell took; helpers proved = helpers certified on the cut "
              "(`proved_local`); final proof starts = the dispatch of the cut-model final on the case clock (\"none\" "
              "= both properties were settled during learning). Times are credited offsets on the case clock "
              "(`credit.<rd|pc>.offset_seconds`).",
              "- Cross-check of the RD, PC, rounds and helpers rows against Table 4 of report-2026-12-03: %s." % (
                  "all M1 entries agree" if xc["checked"] and not xc["mismatch"] else
                  "; ".join(xc["mismatch"]) + ". Where a difference is 1 s, the record's value ends in .48 "
                  "(e.g. 626.48 s): these differences are consistent with the report having rounded a value already "
                  "rounded to 0.1 s; this table rounds the record directly (half up)")]
    return "\n".join(lines) + "\n"


def m1_keys(m1):
    data = m1["data"]
    k = {}
    for cap in ("cap2", "cap4"):
        n = [sum(1 for ins in M1_ROUNDS_CASES for p in PROPS if data[cap][ins][j][p] is not None) for j in (0, 1)]
        k["m1r_%s_proved_of_8" % cap] = "%d / %d" % tuple(n)
    k["m1r_table4_mismatches"] = len(m1["xcheck"]["mismatch"])
    return k


# ============================================================ 5. RQ4 cut choice

def _guard_steps(path):
    """[(seq, end offset, next event kind)] from a guard.jsonl; next kind = 'contract', 'helper' or None."""
    if not os.path.isfile(path):
        raise RecordError("missing record: %s" % path)
    ev = []
    with open(path) as f:
        for line in f:
            if line.strip():
                try:
                    ev.append(json.loads(line))
                except ValueError as e:
                    raise RecordError("malformed JSON line in %s: %s" % (path, e))
    steps = []
    for i, e in enumerate(ev):
        if e.get("event") != "step_end":
            continue
        nxt = None
        for e2 in ev[i + 1:]:
            if e2.get("event") == "turn_start":
                nxt = e2.get("kind")
                break
            if e2.get("event") == "step_start":
                break
        steps.append((e["seq"], e["monotonic"] - e["t0"], nxt))
    if not steps:
        raise RecordError("%s: no step_end" % path)
    return steps


def contract_complete(guard_path, labels):
    """Case-clock offset at which the contract is complete, and the number of contract rounds.

    Complete = end of the first controller step that is not followed by a contract round, provided no property
    ends with a false (spurious) counterexample. Upper bound: the step also contains the run after the consumer.
    """
    steps = _guard_steps(guard_path)
    rounds = sum(1 for s in steps if s[2] == "contract")
    if any(l == "abstract_cex_unresolved" for l in labels):
        return None, rounds
    for seq, t, nxt in steps:
        if nxt != "contract":
            return t, rounds
    return None, rounds


def _x_cell_ids(ins, arm):
    scratch = None if ins in ("andi", "sb", "slt") else (
        "rx-%s-%s-rcasf-%d" % (arm, ins, 2 if ins == "add" else 1))
    given = "rx-%s-%s-rcasfs-%s-1" % (arm, ins, "add" if ins == "bge" else "bge")
    return scratch, given


def cut2_cell(stage_x, cid):
    fpath = os.path.join(stage_x, "cells", cid, "fresh.json")
    f = load_json(fpath)
    if f.get("outcome") != "completed":
        raise RecordError("%s: outcome %r" % (fpath, f.get("outcome")))
    fin = need(f, "final", fpath)
    if fin.get("label") != "final_completed":
        raise RecordError("%s: final label %r (not a valid cell)" % (fpath, fin.get("label")))
    cr = need(f, "credit", fpath)
    out, labels = {"cell": cid}, []
    for p in PROPS:
        c = need(cr, p, fpath + ":credit")
        if c.get("credited") is True:
            v = float(need(c, "offset_seconds", fpath))
            out[p] = v if v <= CLOCK_LIMIT else None
            out[p + "_label"] = None
        else:
            out[p] = None
            out[p + "_label"] = c.get("label")
            labels.append(c.get("label"))
    t, rounds = contract_complete(os.path.join(stage_x, "runs", cid, "guard.jsonl"), labels)
    out.update({"contract_t": t, "contract_rounds": rounds, "final_start": fin.get("dispatch_offset")})
    return out


def cut1_cell(n_root, cid):
    rpath = os.path.join(n_root, "stage-4/reports", cid + ".json")
    rep = load_json(rpath)
    cr = need(rep, "credit", rpath)
    labels = [need(cr, p, rpath).get("label") for p in PROPS if need(cr, p, rpath).get("credited") is not True]
    t, rounds = contract_complete(os.path.join(n_root, "stage-4/runs", cid, "guard.jsonl"), labels)
    return {"cell": cid, "contract_t": t, "contract_rounds": rounds, "false_cex": "abstract_cex_unresolved" in labels}


def cut1_fresh_seconds(n_root, cid):
    """{prop: seconds|None} from stage-4/cells/<cid>/fresh.json `/credit/<prop>` (unrounded)."""
    path = os.path.join(n_root, "stage-4/cells", cid, "fresh.json")
    cr = need(load_json(path), "credit", path)
    out = {}
    for p in PROPS:
        c = need(cr, p, path + ":credit")
        if c.get("credited") is True:
            v = float(need(c, "offset_seconds", path + ":credit." + p))
            out[p] = v if v <= CLOCK_LIMIT else None
        elif c.get("credited") is False:
            out[p] = None
        else:
            raise RecordError("%s: credit.%s.credited is not a boolean" % (path, p))
    return out


def collect_cut(n_root, w_root, stage4):
    stage_x = os.path.join(w_root, "boundary-rfram-2026-12-01/stage-x")
    out = {}
    for arm, kind in (("BC", "bc"), ("M1", "m1r")):
        out[arm] = {}
        for ins in INSTRUCTIONS:
            c1 = []
            for d in (41, 42, 43):
                e = stage4[arm][d][ins]
                if e["status"] != "valid":
                    raise RecordError("stage-4 %s %s draw %d is %s" % (arm, ins, d, e["status"]))
                dd = e["repeat"]["draw"] if "repeat" in e else d
                info = cut1_cell(n_root, "a8-%s-%s-%d" % (kind, ins, dd))
                fr = cut1_fresh_seconds(n_root, "a8-%s-%s-%d" % (kind, ins, dd))
                for p in PROPS:  # shown seconds = the cell's own record rounded once; must agree with the check
                    if (fr[p] is None) != (e[p] is None) or (fr[p] is not None and abs(fr[p] - e[p]) > 0.05 + 1e-9):
                        raise RecordError("a8-%s-%s-%d %s: fresh.json %r, check record %r" % (kind, ins, dd, p, fr[p],
                                                                                                e[p]))
                info.update({"rd": fr["rd"], "pc": fr["pc"], "draw": dd})
                c1.append(info)
            s_id, g_id = _x_cell_ids(ins, kind)
            out[arm][ins] = {"cut1": c1, "scratch": cut2_cell(stage_x, s_id) if s_id else None,
                             "given": cut2_cell(stage_x, g_id)}
    xc = crosscheck_table6(dec3_report(w_root), out)
    return {"data": out, "xcheck": xc}


def _c2(e):
    if e is None:
        return "n.r."
    vals = []
    for p in PROPS:
        if e[p] is not None:
            vals.append(fmt_sec(e[p]))
        elif e[p + "_label"] == "abstract_cex_unresolved":
            vals.append("false")
        else:
            vals.append(DASH)
    return " / ".join(vals)


def crosscheck_table6(report_path, out):
    if not os.path.isfile(report_path):
        return ["report not found: %s" % report_path]
    with open(report_path) as f:
        text = f.read()
    i = text.find("**Table 6. BC and M1 in the three conditions**")
    j = text.find("| **Proved** |", i)
    if i < 0 or j < 0:
        return ["Table 6 not found"]
    mism = []
    for line in text[i:j].splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) != 7 or cells[0].lower() not in INSTRUCTIONS:
            continue
        ins = cells[0].lower()
        for arm, a, b in (("BC", 2, 3), ("M1", 5, 6)):
            for cond, want in (("scratch", cells[a]), ("given", cells[b])):
                got = _c2(out[arm][ins][cond])
                if want != got:
                    mism.append("%s %s %s: report %r, records %r" % (arm, ins.upper(), cond, want, got))
    return mism


def _contract_cell(e, cond):
    if e is None:
        return "n.r."
    if e["contract_t"] is None:
        return "not complete (%d rounds; final from %s)" % (e["contract_rounds"], fmt_sec(e["final_start"]))
    return fmt_sec(e["contract_t"])


def render_cut(cut):
    data = cut["data"]
    lines = ["**BC and M1 at two cuts** (RD / PC; seconds on the case clock; \"%s\" = not proved in 1,800 s; "
             "\"false\" = the contract rounds ran out with a false counterexample still present; \"n.r.\" = not run. "
             "Cut 1: draws 41 / 42 / 43 of the all-8 rerun; Cut 2: one draw per cell, December 2)" % DASH, "",
             "| Case | Row | BC, Cut 1 | BC, Cut 2 from scratch | BC, Cut 2 contract given | M1, Cut 1 | "
             "M1, Cut 2 from scratch | M1, Cut 2 contract given |", "|---|---|---|---|---|---|---|---|"]
    for ins in INSTRUCTIONS:
        for k, label in ((0, "RD"), (1, "PC"), (2, "Contract complete at")):
            cells = []
            for arm in ("BC", "M1"):
                e = data[arm][ins]
                if k < 2:
                    p = PROPS[k]
                    cells.append(" / ".join(fmt_sec(x[p]) for x in e["cut1"]))
                    for cond in ("scratch", "given"):
                        c = e[cond]
                        if c is None:
                            cells.append("n.r.")
                        elif c[p] is not None:
                            cells.append(fmt_sec(c[p]))
                        else:
                            cells.append("false" if c[p + "_label"] == "abstract_cex_unresolved" else DASH)
                else:
                    cells.append(" / ".join(fmt_sec(x["contract_t"]) if x["contract_t"] is not None else "not complete"
                                            for x in e["cut1"]))
                    cells.append(_contract_cell(e["scratch"], "scratch"))
                    cells.append(_contract_cell(e["given"], "given"))
            lines.append("| %s | %s | %s |" % (ins.upper() if k == 0 else "", label, " | ".join(cells)))
    cnt = cut_counts(cut)
    lines.append("| **Proved** | | %s | %s | %s | %s | %s | %s |" % (
        cnt["BC"]["cut1"], cnt["BC"]["scratch"], cnt["BC"]["given"], cnt["M1"]["cut1"], cnt["M1"]["scratch"],
        cnt["M1"]["given"]))
    e4 = expectation4(cut)
    lines += ["", "Notes.", "",
              "- Cut 1 (`rf_ram`): stage-4 cells `a8-<bc|m1r>-<case>-<41|42|43>` (the registered technical repeat "
              "draw 53 replaces draw 43 where stage 4 registered one); RD / PC from the cell's own record "
              "`stage-4/cells/<cell>/fresh.json` (`credit.<prop>.offset_seconds`) rounded once to a whole second, as "
              "in Table 1.",
              "- Cut 2 (`rf_ram_if`), December 2 cells under `boundary-rfram-2026-12-01/stage-x/cells/` "
              "(`fresh.json` credit): from scratch = `rx-<bc|m1r>-<case>-rcasf-1` (ADD: `-rcasf-2`; draw 1 ended in "
              "an infrastructure failure of the final); contract given = `rx-<bc|m1r>-<case>-rcasfs-bge-1` (BGE: "
              "`-rcasfs-add-1`): a complete contract set learned earlier on another instruction, every law proved "
              "again in the cell on the case clock. ANDI, SB, SLT were not run from scratch.",
              "- Contract complete at = case-clock end of the first controller step after which no contract round "
              "is started (read from the cell's `guard.jsonl`; an upper bound, the step also contains the run after "
              "the consumer check), provided no property of the cell ends with a false counterexample. For "
              "\"contract given\" this step contains the re-proof of the given laws and the first check of the cut "
              "model; its time does not include the time it took to learn the set in a separate 3,600 s run (BGE set "
              "1,539 s, ADD set 1,305 s; report-2026-12-03, Table 8). "
              "\"not complete\" = the rounds ran out; the final then started at the time given.",
              "- Cross-check of the Cut 2 columns against Table 6 of report-2026-12-03: %s." % (
                  "all entries agree" if not cut["xcheck"] else "; ".join(cut["xcheck"])),
              "- Stage-4 expectation 4 (`stage-4/PROTOCOL.md`: \"In all 54 BC / M1 cells the contract is complete "
              "after one round (the x0 law), 81–220 s into the case; no cell ends with a false counterexample still "
              "present\"): %s" % e4["text"]]
    return "\n".join(lines) + "\n"


def cut_counts(cut):
    data = cut["data"]
    out = {}
    for arm in ("BC", "M1"):
        c1 = [sum(1 for ins in INSTRUCTIONS for p in PROPS if data[arm][ins]["cut1"][j][p] is not None)
              for j in range(3)]
        out[arm] = {"cut1": "%d / %d / %d of 18" % tuple(c1)}
        for cond in ("scratch", "given"):
            cells = [data[arm][ins][cond] for ins in INSTRUCTIONS if data[arm][ins][cond] is not None]
            n = sum(1 for c in cells for p in PROPS if c[p] is not None)
            out[arm][cond] = "%d of %d" % (n, 2 * len(cells))
    return out


def expectation4(cut):
    cells = [x for arm in ("BC", "M1") for ins in INSTRUCTIONS for x in cut["data"][arm][ins]["cut1"]]
    rounds = {}
    for x in cells:
        rounds.setdefault(x["contract_rounds"], []).append(x)
    ts = [x["contract_t"] for x in cells if x["contract_t"] is not None]
    false_cex = [x["cell"] for x in cells if x["false_cex"]]
    incomplete = [x["cell"] for x in cells if x["contract_t"] is None]
    one = len(rounds.get(1, []))
    other = {r: sorted(set(x["cell"].split("-")[2] for x in v)) for r, v in rounds.items() if r != 1}
    parts = ["%d of %d cells took one contract round" % (one, len(cells))]
    for r, ins in sorted(other.items()):
        parts.append("%d took %d (%s: %s)" % (len(rounds[r]), r, "no round needed" if r == 0 else "rounds",
                                              ", ".join(i.upper() for i in ins)))
    in_range = all(81 <= t <= 220 for t in ts)
    text = ("%s; the contract was complete at %s–%s s (%s the expected 81–220 s); %s; %s. "
            "Expectation 4 %s." % (
                "; ".join(parts), fmt1(min(ts)), fmt1(max(ts)), "inside" if in_range else "not all inside",
                "every cell completed its contract" if not incomplete else "not complete in %s" % ", ".join(incomplete),
                "no cell ends with a false counterexample" if not false_cex else "false counterexample in %s" %
                ", ".join(false_cex),
                "holds" if (one == len(cells) and in_range and not false_cex and not incomplete) else
                "is wrong as stated" + (" in the number of rounds and the time range" if one != len(cells) and
                                        not in_range else "")))
    return {"text": text, "one_round": one, "cells": len(cells), "min": min(ts), "max": max(ts),
            "false_cex": false_cex, "holds": one == len(cells) and in_range and not false_cex and not incomplete}


def cut_keys(cut):
    cnt = cut_counts(cut)
    e4 = expectation4(cut)
    k = {}
    for arm in ("BC", "M1"):
        for cond in ("cut1", "scratch", "given"):
            k["cut_%s_%s_proved" % (arm.lower(), cond)] = cnt[arm][cond]
    given = [cut["data"][a][i]["given"]["contract_t"] for a in ("BC", "M1") for i in INSTRUCTIONS
             if cut["data"][a][i]["given"]["contract_t"] is not None]
    k.update({"cut_cut1_contract_min_s": fmt_sec(e4["min"]), "cut_cut1_contract_max_s": fmt_sec(e4["max"]),
              "cut_cut1_one_round_cells": "%d of %d" % (e4["one_round"], e4["cells"]),
              "cut_given_contract_min_s": fmt_sec(min(given)), "cut_given_contract_max_s": fmt_sec(max(given)),
              "cut_expectation4": "holds" if e4["holds"] else "wrong", "cut_table6_mismatches": len(cut["xcheck"])})
    return k


# ============================================================ 6. RQ6 pool cost and PC alignment

RQ6_DRAWS = [22, 23, 24, 25, 26, 27]
PCISH = r"[A-Za-z0-9_.]*(?:pc|adr)[A-Za-z0-9_]*"
ALIGN_RES = [
    re.compile(PCISH + r"\s*\[\s*1\s*:\s*0\s*\]"),
    re.compile(PCISH + r"\s*\[\s*[01]\s*(?::\s*[01]\s*)?\]"),
    re.compile(PCISH + r"\s*\)?\s*&\s*(?:3|2'b11|32'h0*3|'h3|32'd3)\b"),
    re.compile(PCISH + r"\s*%\s*4\b"),
]


def states_alignment(expr):
    """True if the expression constrains the low two bits of a PC-like or address signal."""
    return any(r.search(expr) for r in ALIGN_RES)


def collect_pool_cost(n_root):
    s2 = os.path.join(n_root, "stage-2")
    cpath = os.path.join(s2, "bhs/collect.json")
    runs = need(load_json(cpath), "runs", cpath)
    out = {"draws": {}, "bge": {}, "rounding": []}
    for d in RQ6_DRAWS:
        hpath = os.path.join(s2, "pools/d%d-helpers.json" % d)
        hl = need(load_json(hpath), "helpers", hpath)
        expr = {}
        for h in hl:
            expr["%s/%s" % (need(h, "case", hpath), need(h, "candidate_id", hpath))] = need(h, "expression", hpath)
        out["draws"][d] = {}
        for T in (450, 600):
            rs = [r for r in runs if r.get("draw") == d and r.get("cutoff") == T]
            if not rs:
                raise RecordError("%s: no BH-S runs for draw %d, T = %d" % (cpath, d, T))
            cases = [r["case"] for r in rs]
            if len(set(cases)) != len(cases):
                raise RecordError("%s: more than one run for one case in draw %d, T = %d" % (cpath, d, T))
            for r in rs:
                if r.get("valid") is not True:
                    raise RecordError("%s: run %s is not valid" % (cpath, r.get("id")))
            pools = set(tuple(r["pool"]) for r in rs)
            if len(pools) != 1:
                raise RecordError("%s: runs of draw %d, T = %d use different pools" % (cpath, d, T))
            pool = list(pools.pop())
            missing = [p for p in pool if p not in expr]
            if missing:
                raise RecordError("%s: pool helpers without an expression: %s" % (hpath, missing))
            not_proved = sorted(set(h["source"] for r in rs for h in r["helpers"] if h.get("status") != "proven"))
            secs = []
            for r in rs:
                rdir = run_dir(n_root, "*-s2bhs-%s-*" % r["id"], r.get("run_dir"), r["id"])
                mk = _first_mark(_jsonl(os.path.join(rdir, "events.jsonl")), "prove_start", last=True)
                if mk is None:
                    raise RecordError("%s: no prove_start mark" % rdir)
                raw = float(mk["epoch_ms"]) / 1000.0 - session_start(os.path.join(rdir, "manifest.json"))
                if abs(raw - float(r["pool_phase_s"])) > 0.0051:
                    raise RecordError("%s: pool phase %.4f from the run, %s in collect.json" % (
                        r["id"], raw, r["pool_phase_s"]))
                if fmt1h(raw) != fmt1(float(r["pool_phase_s"])):
                    out["rounding"].append("%s: %s s (stored %.2f, which would show %s)" % (
                        r["id"], fmt1h(raw), float(r["pool_phase_s"]), fmt1(float(r["pool_phase_s"]))))
                secs.append(raw)
            out["draws"][d][T] = {"runs": len(rs), "pool_size": len(pool), "sizes": sorted(set(r["pool_size"] for r in rs)),
                                  "median": median(secs), "min": min(secs), "max": max(secs),
                                  "align": [p for p in pool if states_alignment(expr[p])], "not_proved": not_proved}
        cdir = os.path.join(s2, "p2/cells/s2c-d%d-bge" % d)
        cpath2 = os.path.join(cdir, "cell.json")
        cell = load_json(cpath2)
        rounds = need(cell, "rounds", cpath2)
        if not rounds:
            raise RecordError("%s: BGE cell has no learning round" % cpath2)
        r0 = rounds[0]
        cands = need(r0, "candidate_list", cpath2 + ":rounds[0]")
        direct = r0.get("direct") or {}
        credits = need(cell, "credits", cpath2)
        proved = {p: (float(credits[p]["case_s"]) if (credits.get(p) or {}).get("credited") else None)
                  for p in PROPS}
        out["bge"][d] = {"cell": "s2c-d%d-bge" % d, "pool_key": cell.get("pool_key"),
                         "candidates": [c["id"] for c in cands],
                         "align": [{"id": c["id"], "direct": direct.get(c["id"]),
                                    "certified": c["id"] in (r0.get("certified") or [])}
                                   for c in cands if states_alignment(c["expression"])],
                         "certified": list(r0.get("certified") or []), "proved": proved,
                         "how": {p: (credits.get(p) or {}).get("how") for p in PROPS},
                         "end": cell.get("end"),
                         "later_rounds": [{"batch": r.get("batch"), "outcome": r.get("outcome"),
                                           "candidates": r.get("candidates")} for r in rounds[1:]]}
    return out


def render_pool_cost(pc):
    lines = ["**BH-S: cost of re-proving the shared pool, and PC-alignment facts** (draws 22–27; T = time at which "
             "the pool is closed; one BH-S session per instruction)", "",
             "| Draw | T | Sessions | Pool size | Re-proof seconds, median (range) | Pool helpers stating PC alignment |",
             "|---|---|---|---|---|---|"]
    for d in RQ6_DRAWS:
        for T in (450, 600):
            x = pc["draws"][d][T]
            lines.append("| %d | %d | %d | %d | %s (%s–%s) | %s |" % (
                d, T, x["runs"], x["pool_size"], fmt1h(x["median"]), fmt1h(x["min"]), fmt1h(x["max"]),
                ", ".join("`%s`" % a for a in x["align"]) or "none"))
    lines += ["", "**BH-S+ (schedule C, T = 600): the BGE cell's first learning round**", "",
              "| Draw | Candidates in round 1 | Stating PC alignment (result on the full design) | Certified | "
              "BGE RD / PC |", "|---|---|---|---|---|"]
    for d in RQ6_DRAWS:
        b = pc["bge"][d]
        al = ", ".join("`%s` (%s)" % (a["id"], a["direct"]) for a in b["align"]) or "none"
        lines.append("| %d | %d | %s | %d | %s / %s |" % (d, len(b["candidates"]), al, len(b["certified"]),
                                                          fmt_sec(b["proved"]["rd"]), fmt_sec(b["proved"]["pc"])))
    open_ = [d for d in RQ6_DRAWS if pc["bge"][d]["proved"]["pc"] is None or pc["bge"][d]["proved"]["rd"] is None]
    why = []
    for d in open_:
        b = pc["bge"][d]
        refuted = [a["id"] for a in b["align"] if a["direct"] == "refuted_global"]
        later = []
        for r in b["later_rounds"]:
            if r["outcome"] == "empty_batch":
                later.append("round %s: the model returned no candidate (`empty_batch`)" % r["batch"])
            elif r["outcome"] == "repeated_cti":
                later.append("round %s: not requested, the counterexample to induction repeated (`repeated_cti`)"
                             % r["batch"])
            else:
                later.append("round %s: `%s` (%s)" % (r["batch"], r["outcome"], ", ".join(r["candidates"] or [])
                                                      or "no candidate"))
        end = b["end"] or {}
        why.append("draw %d: the alignment candidate%s %s %s on the full design (`refuted_global`: the whole "
                   "expression is false in the original design, which also states more than alignment; the record "
                   "does not say which part fails). Later rounds: %s. The learning lane ended (`%s`, lane A `%s`) at "
                   "session second %s; the pool final did not prove BGE" % (
                       d, "s" if len(refuted) != 1 else "", ", ".join("`%s`" % r for r in refuted) or "(none)",
                       "were refuted" if len(refuted) != 1 else "was refuted", "; ".join(later) or "none",
                       end.get("reason"), (end.get("lanes") or {}).get("A"),
                       fmt_sec(end.get("t")) if end.get("t") is not None else "?"))
    lines += ["", "Notes.", "",
              "- Sources: `stage-2/bhs/collect.json` (one record per BH-S session: `pool`, `pool_size`, "
              "`pool_phase_s`), `stage-2/pools/d<d>-helpers.json` (the helper expressions), "
              "`stage-2/p2/cells/s2c-d<d>-bge/cell.json` (`rounds[0].candidate_list`, `rounds[0].direct`, `credits`).",
              "- Re-proof seconds = `pool_phase_s`: the time the session spends proving the pool helpers on the "
              "instruction's own design before its final proof; median and range over the instructions run at that "
              "T. Every pool helper was proved in every session%s." % (
                  "" if not any(pc["draws"][d][T]["not_proved"] for d in RQ6_DRAWS for T in (450, 600)) else
                  " except: " + "; ".join("draw %d T %d: %s" % (d, T, ", ".join(pc["draws"][d][T]["not_proved"]))
                                          for d in RQ6_DRAWS for T in (450, 600) if pc["draws"][d][T]["not_proved"])),
              "- Each session's re-proof seconds are read from its run directory, copied from the server to "
              "`server-runs/<run directory>` (the one named in `collect.json` `run_dir`, matched by its last path "
              "component): `epoch_ms` / 1000 of the last `cf_mark` `prove_start` in `events.jsonl` minus the session "
              "start (`manifest.json` `created_utc` + `queue_seconds`), rounded once, half up, to 0.1 s (median and "
              "range from these values). `collect.json` stores `pool_phase_s` rounded to 0.01 s; rounding that stored "
              "value again would show a different tenth for: %s." % ("; ".join(pc["rounding"]) or "none"),
              "- \"Stating PC alignment\" is a search of the expressions, not of the names: an expression that "
              "constrains the two low bits of a signal whose name contains `pc` or `adr` (`[1:0]`, bit 0 or 1, `& 3`, "
              "`% 4`).",
              "- BGE RD / PC: the BH-S+ credit (`credits.<rd|pc>.case_s`, case clock; \"%s\" = not credited). In every "
              "proved draw the credit came from the learning lane's retry after the alignment helper was certified "
              "(`how`: %s)." % (DASH, ", ".join(sorted(set(str(pc["bge"][d]["how"]["pc"]) for d in RQ6_DRAWS
                                                            if pc["bge"][d]["proved"]["pc"] is not None))))]
    if why:
        lines.append("- Open BGE: " + " ".join(why) + ".")
    return "\n".join(lines) + "\n"


def pool_keys(pc):
    k = {}
    allsecs = []
    for d in RQ6_DRAWS:
        for T in (450, 600):
            x = pc["draws"][d][T]
            allsecs += [x["min"], x["max"]]
    k["pool_reprove_min_s"] = fmt1h(min(allsecs))
    k["pool_reprove_max_s"] = fmt1h(max(allsecs))
    k["pool_align_helpers"] = sum(len(pc["draws"][d][T]["align"]) for d in RQ6_DRAWS for T in (450, 600))
    k["pool_bge_proved_draws"] = ", ".join(str(d) for d in RQ6_DRAWS if pc["bge"][d]["proved"]["pc"] is not None
                                           and pc["bge"][d]["proved"]["rd"] is not None)
    k["pool_bge_open_draws"] = ", ".join(str(d) for d in RQ6_DRAWS if pc["bge"][d]["proved"]["pc"] is None
                                         or pc["bge"][d]["proved"]["rd"] is None)
    k["pool_bge_align_proposed_draws"] = ", ".join(str(d) for d in RQ6_DRAWS if pc["bge"][d]["align"])
    return k


# ============================================================ driver

def build(n_root, w_root, rq1, stage4, p2lists, cf, cfnote):
    """Return ({table name: markdown}, {key: value}, summary dict). `cf`: conditional-final corrections and
    `cfnote(draws, arms)`: their notes lines (both from make_tables)."""
    units = collect_m2_helpers(n_root, p2lists, cf)
    rows = collect_m3_time(n_root, rq1)
    rep = collect_replay(n_root)
    m1 = collect_m1_rounds(w_root)
    cut = collect_cut(n_root, w_root, stage4)
    pc = collect_pool_cost(n_root)
    tables = {"rq3-m2-vs-bh": render_m2_helpers(units, cfnote),
              "rq3-m3-vs-bh-time": render_m3_time(rows, cfnote),
              "rq5-replay": render_replay(rep), "rq5-m1-rounds": render_m1_rounds(m1), "rq4-cut": render_cut(cut),
              "rq6-pool-cost": render_pool_cost(pc)}
    keys = {}
    for part in (m2_keys(units), m3_keys(rows), replay_keys(rep), m1_keys(m1), cut_keys(cut), pool_keys(pc)):
        overlap = set(part) & set(keys)
        if overlap:
            raise RecordError("paper keys defined twice: %s" % sorted(overlap))
        keys.update(part)
    summary = {"m2_other": [dict(o, unit=u["unit"]) for u in units for o in u["other"]],
               "m2_forks": {u["unit"]: u["fork"] for u in units if "fork" in u},
               "m3_counts": m3_counts(rows), "m1_table4_mismatch": m1["xcheck"]["mismatch"],
               "cut_table6_mismatch": cut["xcheck"], "cut_expectation4": expectation4(cut)["text"],
               "pool_align": {str(d): {str(T): pc["draws"][d][T]["align"] for T in (450, 600)} for d in RQ6_DRAWS},
               "bge_first_round": {str(d): pc["bge"][d] for d in RQ6_DRAWS}}
    return tables, keys, summary


# ============================================================ second set (December 10): paper groups, RQ6 on draws 22-24

PAPER2_TABLES = ("paper-main-groups", "rq6-three-draws", "rq6-helper-source", "rq6-cti-alignment",
                 "rq4-cut-same-six")
SIX_SCRATCH = ["add", "xori", "srai", "jalr", "sw", "bge"]
COL_BHS600 = "BH-S T = 600"
COL_BHS450 = "BH-S T = 450"
COL_BHSP = "BH-S+ (C, T = 600)"
COL_BH = "BH alone"
GROUPS = [("ADD and XORI", [("add", "rd"), ("add", "pc"), ("xori", "rd"), ("xori", "pc")]),
          ("JALR RD", [("jalr", "rd")]),
          ("BGE RD and PC", [("bge", "rd"), ("bge", "pc")])]


def _group_rows():
    named = set(k for _, ks in GROUPS for k in ks)
    other = [(i, p) for i in INSTRUCTIONS for p in PROPS if (i, p) not in named]
    return GROUPS + [("All other properties", other)]


def _rq4_col(rq4, d, name):
    hdr = rq4[d]["header"]
    if name not in hdr:
        raise RecordError("draw %d RQ4 table has no column %r" % (d, name))
    j = hdr.index(name)
    return {k: v[j][0] for k, v in rq4[d]["rows"].items()}


def _main_columns(rq1, stage4, rq4):
    """{column: {draw index 0..2: {(ins, p): seconds|None}}}."""
    cols = {}
    for m in ("B0", "BC", "M1"):
        cols[m] = []
        for d in (41, 42, 43):
            per = {}
            for ins in INSTRUCTIONS:
                e = stage4[m][d][ins]
                if e["status"] != "valid":
                    raise RecordError("stage-4 %s %s draw %d is %s" % (m, ins, d, e["status"]))
                for p in PROPS:
                    per[(ins, p)] = e[p]
            cols[m].append(per)
    for m in ("BH", "M3"):
        cols[m] = [{(ins, p): rq1[m][d][ins][p] for ins in INSTRUCTIONS for p in PROPS} for d in RQ3_DRAWS]
    cols["BH-S (T = 600)"] = [_rq4_col(rq4, d, COL_BHS600) for d in RQ3_DRAWS]
    cols["BH-S+ (C, T = 600)"] = [_rq4_col(rq4, d, COL_BHSP) for d in RQ3_DRAWS]
    return cols


MAIN_COLS = ["B0", "BC", "M1", "BH", "M3", "BH-S (T = 600)", "BH-S+ (C, T = 600)"]


def parse_table1_proved(rq1_text):
    """Per-draw proved counts of the five columns of the generated Table 1."""
    for line in rq1_text.splitlines():
        if line.startswith("| **Proved (of 18)** |"):
            cells = [c.strip() for c in line.strip().strip("|").split("|")][2:]
            return [[int(x) for x in c.split(" / ")] for c in cells]
    raise RecordError("Table 1 text has no 'Proved (of 18)' row")


def collect_main_groups(rq1, stage4, rq4, rq1_text):
    cols = _main_columns(rq1, stage4, rq4)
    rows = []
    for name, keys in _group_rows():
        rows.append((name, 3 * len(keys), {c: sum(1 for per in cols[c] for k in keys if per[k] is not None)
                                           for c in MAIN_COLS}))
    total = {c: sum(1 for per in cols[c] for k in per if per[k] is not None) for c in MAIN_COLS}
    t1 = parse_table1_proved(rq1_text)
    check = []
    for c, counts in zip(["B0", "BC", "M1", "BH", "M3"], t1):
        check.append((c, sum(counts), total[c]))
    return {"rows": rows, "total": total, "check": check}


def render_main_groups(mg, cfnote):
    lines = ["**Properties proved inside 1,800 s, summed over three draws** (B0, BC, M1: draws 41–43; BH (= M2), M3, "
             "BH-S, BH-S+: draws 22–24)", "",
             "| Properties | Max | %s |" % " | ".join(MAIN_COLS), "|---|---|%s" % ("---|" * len(MAIN_COLS))]
    for name, mx, cnt in mg["rows"]:
        lines.append("| %s | %d | %s |" % (name, mx, " | ".join(str(cnt[c]) for c in MAIN_COLS)))
    lines.append("| **Total** | 54 | %s |" % " | ".join("**%d**" % mg["total"][c] for c in MAIN_COLS))
    ok = all(a == b for _, a, b in mg["check"])
    lines += ["", "Notes.", "",
              "- B0, BC, M1: stage-4 check records (`stage-4/checks/a8-<b0|bc|m1r>-<case>-<41|42|43>.json`, "
              "`credit_seconds`), with the registered technical repeat (draw 53) in place of draw 43 where stage 4 "
              "registered one; BH: `stage-2/pools/d<d>-p2list.json` (`bh_alone`); M3: "
              "`stage-1/m2c/cells/a8-m2c-<case>-<d>/audit.json` — the same values as Table 1 (`rq1-table1.md`).",
              "- BH-S (T = 600) and BH-S+ (schedule C, T = 600): the stage-2 draw tables "
              "`stage-2/checks/d<22|23|24>-table.md`, columns \"%s\" and \"%s\" (the tables `rq4-main.md` and "
              "`rq4-per-draw.md` are built from the same files)." % (COL_BHS600, COL_BHSP),
              "- A property counts when the record gives a time of at most 1,800 s on the case clock. "
              "\"All other properties\" = the 11 properties not named above (ANDI, SB, SLT, SRAI, SW: RD and PC; "
              "JALR PC).",
              "- Check against Table 1: the totals of the first five columns, recomputed here, %s the per-draw "
              "\"Proved (of 18)\" row of `rq1-table1.md` summed over the three draws (%s)." % (
                  "equal" if ok else "DIFFER from",
                  "; ".join("%s %d vs %d" % (c, a, b) for c, a, b in mg["check"]))]
    lines += cfnote(RQ3_DRAWS, ("bh",))
    return "\n".join(lines) + "\n"


def main_group_keys(mg):
    k = {}
    short = {"B0": "b0", "BC": "bc", "M1": "m1", "BH": "bh", "M3": "m3", "BH-S (T = 600)": "bhs600",
             "BH-S+ (C, T = 600)": "bhsplus"}
    gshort = {"ADD and XORI": "addxori", "JALR RD": "jalrrd", "BGE RD and PC": "bge", "All other properties": "other"}
    for name, mx, cnt in mg["rows"]:
        for c in MAIN_COLS:
            k["pmg_%s_%s" % (gshort[name], short[c])] = cnt[c]
    for c in MAIN_COLS:
        k["pmg_total_%s" % short[c]] = mg["total"][c]
    k["pmg_table1_check"] = "agree" if all(a == b for _, a, b in mg["check"]) else "differ"
    return k


# ------------------------------------------------------------ rq6-three-draws

THREE_COLS = [COL_BH, COL_BHS450, COL_BHS600, COL_BHSP]


def instr_total(per):
    tot = 0
    for ins in INSTRUCTIONS:
        v = [per[(ins, p)] for p in PROPS]
        tot += int(CLOCK_LIMIT) if any(x is None for x in v) else max(v)
    return tot


def collect_three(rq4, pc):
    out = {"draws": {}}
    for d in RQ3_DRAWS:
        cols = {c: _rq4_col(rq4, d, c) for c in THREE_COLS}
        summ = rq4[d]["summary"]
        hdr = rq4[d]["header"]
        e = {"cols": cols, "proved": {}, "total": {}}
        for c in THREE_COLS:
            n = sum(1 for v in cols[c].values() if v is not None)
            j = hdr.index(c)
            t_rec = instr_total(cols[c])
            t = summ["Total time of the nine instructions (s)"][j]
            if n != summ["Proved (of 18)"][j] or abs(t_rec - t) > 9:
                raise RecordError("draw %d column %r: recomputed %d / %d differ from the table's bottom rows %d / %d"
                                  % (d, c, n, t_rec, summ["Proved (of 18)"][j],
                                     summ["Total time of the nine instructions (s)"][j]))
            e["proved"][c], e["total"][c] = n, t
        later = []
        for c in (COL_BHS600, COL_BHSP):
            for ins in INSTRUCTIONS:
                for p in PROPS:
                    b, x = cols[COL_BH][(ins, p)], cols[c][(ins, p)]
                    if b is not None and (x is None or x > b):
                        later.append({"col": c, "ins": ins, "p": p, "bh": b, "x": x})
        e["later"] = later
        e["pool"] = {T: pc["draws"][d][T] for T in (450, 600)}
        out["draws"][d] = e
    return out


def _pct(new, base):
    return int(round(100.0 * (new - base) / base)) if base else 0


def _pcts(x):
    return ("%+d %%" % x).replace("-", "−")


def render_three(th, cfnote):
    D = RQ3_DRAWS
    lines = ["**RQ6 on draws 22–24: BH alone against BH-S and BH-S+** (proved of 18 and total time per draw; change "
             "of total time against BH alone)", "",
             "| Column | %s | Three draws |" % " | ".join("Draw %d" % d for d in D), "|---|---|---|---|---|"]
    for c in THREE_COLS:
        cells = []
        for d in D:
            e = th["draws"][d]
            s = "%d of 18 · %s s" % (e["proved"][c], fmt_sec(e["total"][c]))
            if c != COL_BH:
                s += " (%s)" % _pcts(_pct(e["total"][c], e["total"][COL_BH]))
            cells.append(s)
        n = sum(th["draws"][d]["proved"][c] for d in D)
        t = sum(th["draws"][d]["total"][c] for d in D)
        tb = sum(th["draws"][d]["total"][COL_BH] for d in D)
        s = "%d of 54 · %s s" % (n, fmt_sec(t)) + ("" if c == COL_BH else " (%s)" % _pcts(_pct(t, tb)))
        lines.append("| %s | %s | %s |" % (c, " | ".join(cells), s))
    lines += ["", "**The two gaps per draw** (BGE RD / PC; JALR RD; seconds on the case clock, \"%s\" = not proved)"
              % DASH, "", "| Draw | Property | %s |" % " | ".join(THREE_COLS), "|---|---|---|---|---|---|"]
    for d in D:
        cols = th["draws"][d]["cols"]
        for ins, p in (("bge", "rd"), ("bge", "pc"), ("jalr", "rd")):
            lines.append("| %d | %s %s | %s |" % (d, ins.upper(), p.upper(),
                                                   " | ".join(fmt_sec(cols[c][(ins, p)]) for c in THREE_COLS)))
    lines += ["", "**Pool per draw**", "", "| Draw | T | Pool size | Re-proof seconds, median (range) |",
              "|---|---|---|---|"]
    for d in D:
        for T in (450, 600):
            x = th["draws"][d]["pool"][T]
            lines.append("| %d | %d | %d | %s (%s–%s) |" % (d, T, x["pool_size"], fmt1(x["median"]), fmt1(x["min"]),
                                                            fmt1(x["max"])))
    later = [(d, x) for d in D for x in th["draws"][d]["later"]]
    lines += ["", "**Properties where BH-S (T = 600) or BH-S+ ends later than BH alone on the same draw**", "",
              "| Draw | Column | Property | BH alone | Column | Later by |", "|---|---|---|---|---|---|"]
    for d, x in later:
        lines.append("| %d | %s | %s %s | %s | %s | %s |" % (
            d, x["col"], x["ins"].upper(), x["p"].upper(), fmt_sec(x["bh"]), fmt_sec(x["x"]),
            "not proved" if x["x"] is None else "%d s" % (x["x"] - x["bh"])))
    if not later:
        lines.append("| — | — | none | | | |")
    lines += ["", "Notes.", "",
              "- Source: the stage-2 draw tables `stage-2/checks/d<22|23|24>-table.md` (whole seconds on the case "
              "clock, as stored), the same files behind `rq4-main.md`. Totals are the tables' bottom rows (computed by stage 2 "
              "from unrounded times); proved counts and totals are recomputed here from the rounded rows and checked "
              "against them (the script refuses if a count differs or a total differs by more than 9 s of rounding).",
              "- Total time, as stage 2 registered it (`stage-2/PROTOCOL.md`, Credit): \"total time of the nine "
              "instructions = sum over instructions of max(RD, PC) when both have a time, else 1,800\". Change = "
              "(column − BH alone) / BH alone, whole percent; for three draws, of the summed totals.",
              "- Pool: `stage-2/bhs/collect.json` (`pool` and `pool_phase_s` of each BH-S session; median and range "
              "over the instructions run at that T).",
              "- \"Ends later\": every property that BH alone proves and the column proves later (any positive "
              "difference of the stored whole seconds; no threshold) or does not prove. %d such cases." % len(later)]
    lines += cfnote(RQ3_DRAWS, ("bh",))
    if cfnote(RQ3_DRAWS, ("bh",)):
        lines.append("- The draw tables are read after that rule is applied (BH alone, and BH-S / BH-S+ where the "
                     "corrected own BH time is <= T); the cells it changes are listed in `rq4-draws-22-24.md`.")
    return "\n".join(lines) + "\n"


def three_keys(th):
    k = {}
    short = {COL_BH: "bh", COL_BHS450: "bhs450", COL_BHS600: "bhs600", COL_BHSP: "bhsplus"}
    tb = sum(th["draws"][d]["total"][COL_BH] for d in RQ3_DRAWS)
    for c in THREE_COLS:
        k["r6t_%s_proved_of_54" % short[c]] = sum(th["draws"][d]["proved"][c] for d in RQ3_DRAWS)
        t = sum(th["draws"][d]["total"][c] for d in RQ3_DRAWS)
        k["r6t_%s_total_s" % short[c]] = fmt_sec(t)
        if c != COL_BH:
            k["r6t_%s_pct" % short[c]] = _pcts(_pct(t, tb))
            per = [_pct(th["draws"][d]["total"][c], th["draws"][d]["total"][COL_BH]) for d in RQ3_DRAWS]
            k["r6t_%s_pct_range" % short[c]] = "%s to %s" % (_pcts(max(per)), _pcts(min(per)))
    k["r6t_later_cases"] = sum(len(th["draws"][d]["later"]) for d in RQ3_DRAWS)
    return k


# ------------------------------------------------------------ rq6-helper-source

PCFETCH_RES = [re.compile(r"(?<![\w.])[\w.]*\bdebug\.pc\s*==\s*[\w.]*\bctrl\.o_ibus_adr(?![\w\[])"),
               re.compile(r"(?<![\w.])[\w.]*\bctrl\.o_ibus_adr\s*==\s*[\w.]*\bdebug\.pc(?![\w\[])")]


def states_pc_fetch(expr):
    return any(r.search(expr) for r in PCFETCH_RES)


def _round_prefix(k):
    return "" if k == 1 else ("child-" if k == 2 else "ag%d-" % k)


def _call_out(cdir, name):
    files = [f for f in glob.glob(os.path.join(cdir, "calls", "*-%s.out" % name))
             if os.path.basename(f).split("-", 1)[1] == name + ".out"]
    if len(files) > 1:
        raise RecordError("%s: %d call outputs for %s" % (cdir, len(files), name))
    return load_json_after_brace(files[0]) if files else None


def candidate_fate(cdir, k, cid):
    pre = _round_prefix(k)
    out = _call_out(cdir, "%sh-proof-%s" % (pre, cid))
    if out is not None:
        v = out.get("verdict")
        return {"proved_global": "certified", "refuted_global": "refuted",
                "pending_global": "pending"}.get(v, "h-proof verdict %s" % v)
    gate = _call_out(cdir, "%sgate" % pre)
    if gate is None:
        return "no gate record"
    row = (gate.get("rows") or {}).get(cid)
    if row is not None:
        return "not proved (gate: %s)" % row.get("gate_verdict")
    for c in (gate.get("admission") or {}).get("candidates") or []:
        if c.get("id") == cid:
            return "not admitted (%s)" % c.get("verdict")
    return "not in the gate record"


def collect_helper_source(n_root):
    s2 = os.path.join(n_root, "stage-2/pools")
    out = {}
    for d in RQ3_DRAWS:
        ppath = os.path.join(s2, "d%d-pools.json" % d)
        pool = need(need(load_json(ppath), "d%d-T600" % d, ppath), "pool", ppath)
        hpath = os.path.join(s2, "d%d-helpers.json" % d)
        expr = {}
        for h in need(load_json(hpath), "helpers", hpath):
            expr["%s/%s" % (h["case"], h["candidate_id"])] = h["expression"]
        entries = []
        for e in pool:
            m = re.match(r"^([a-z]+)/(h_[A-Za-z0-9_]+)@([0-9.]+)$", e)
            if not m:
                raise RecordError("%s: pool entry %r not of the form case/id@seconds" % (ppath, e))
            key = "%s/%s" % (m.group(1), m.group(2))
            if key not in expr:
                raise RecordError("%s: no expression for %s" % (hpath, key))
            entries.append({"case": m.group(1), "id": m.group(2), "t": float(m.group(3)), "expr": expr[key]})
        per_case = {ins: sum(1 for e in entries if e["case"] == ins) for ins in INSTRUCTIONS}
        pcf = [e for e in entries if states_pc_fetch(e["expr"])]
        align = [e for e in entries if states_alignment(e["expr"])]
        # BH alone, BGE unit: candidates proposed before T = 600 that state alignment
        cdir = global_cell_dir(n_root, "bge", d)
        cpath = os.path.join(cdir, "cell.json")
        cell = load_json(cpath)
        bge = []
        for k in (1, 2):
            rp = os.path.join(cdir, ("h" if k == 1 else "h%d" % k) + "-response.json")
            if not os.path.isfile(rp):
                continue
            st = cell["stages"].get(_round_prefix(k) + "gate")
            if not st or "call" not in st:
                continue
            t_prop = float(st["end_t"]) - float(st["call"]["elapsed_seconds_including_queue"])
            for c in need(load_json(rp), "candidates", rp):
                if states_alignment(c.get("expression") or ""):
                    bge.append({"round": k, "id": c["id"], "t": t_prop, "before_T": t_prop <= 600.0,
                                "fate": candidate_fate(cdir, k, c["id"])})
        out[d] = {"size": len(entries), "per_case": per_case, "pcf": pcf, "align": align, "bge": bge}
    return out


def render_helper_source(hs):
    lines = ["**Where the pool helpers come from (T = 600, draws 22–24)**", "",
             "| Draw | Pool size | %s |" % " | ".join(i.upper() for i in INSTRUCTIONS),
             "|---|---|%s" % ("---|" * len(INSTRUCTIONS))]
    for d in RQ3_DRAWS:
        x = hs[d]
        lines.append("| %d | %d | %s |" % (d, x["size"], " | ".join(str(x["per_case"][i]) for i in INSTRUCTIONS)))
    lines += ["", "**Pool helpers with a clause equating the monitored PC with the fetch address**", "",
              "| Draw | Helper | Contributed by | Certified at (s) |", "|---|---|---|---|"]
    for d in RQ3_DRAWS:
        for e in hs[d]["pcf"]:
            lines.append("| %d | `%s` | %s | %s |" % (d, e["id"], e["case"].upper(), fmt1(e["t"])))
        if not hs[d]["pcf"]:
            lines.append("| %d | none | | |" % d)
    lines += ["", "**Pool helpers stating PC alignment (two low bits zero)**", "", "| Draw | Helpers |", "|---|---|"]
    for d in RQ3_DRAWS:
        lines.append("| %d | %s |" % (d, ", ".join("`%s` (%s)" % (e["id"], e["case"].upper())
                                                   for e in hs[d]["align"]) or "none"))
    lines += ["", "**BH alone, BGE unit: candidates stating alignment proposed before T = 600**", "",
              "| Draw | Candidates (round, proposed at, fate) |", "|---|---|"]
    for d in RQ3_DRAWS:
        b = [x for x in hs[d]["bge"] if x["before_T"]]
        lines.append("| %d | %s |" % (d, "; ".join("`%s` (round %d, %s s, %s)" % (x["id"], x["round"], fmt1(x["t"]),
                                                                                  x["fate"]) for x in b) or "none"))
    lines += ["", "Notes.", "",
              "- Pools: `stage-2/pools/d<d>-pools.json` (`d<d>-T600.pool`: contributing instruction, helper id and "
              "certification second on the case clock), expressions from `stage-2/pools/d<d>-helpers.json`.",
              "- Helpers are identified by their expression, not by a replay: a match says the helper states the "
              "clause, not that the final proof uses it.",
              "- PC = fetch address: the expression contains `<...>debug.pc == <...>ctrl.o_ibus_adr` (either order; "
              "whole signals, no bit select, no offset; the clause may sit inside a condition, as in SLT draw 22). SB draw 24 "
              "(`h_pc_datapath_contract`) relates the fetch address to `debug.rvfi_pc_rdata + 4`, not to `debug.pc`, "
              "and is not counted. Alignment: the expression constrains the two low bits of a signal whose "
              "name contains `pc` or `adr` (`[1:0]`, bit 0 or 1, `& 3`, `% 4`), the rule of `rq6-pool-cost.md`.",
              "- BGE unit under BH alone: `stage-1/tools-global/roots/bge-<d>/client/cells/a8-g-bge-<d>/` "
              "(`h-response.json`, `h2-response.json`). Proposed at = start of the round's gate call (the first step "
              "after the model's answer), case clock. Fate: the verdict of the candidate's own helper proof "
              "(`calls/*-h-proof-<id>.out`, `child-` for round 2: certified = `proved_global`, refuted = "
              "`refuted_global`, pending = `pending_global`), else the round's gate record."]
    return "\n".join(lines) + "\n"


def helper_source_keys(hs):
    k = {}
    for d in RQ3_DRAWS:
        k["r6h_d%d_pcfetch" % d] = ", ".join("%s/%s" % (e["case"], e["id"]) for e in hs[d]["pcf"]) or "none"
        k["r6h_d%d_align_in_pool" % d] = len(hs[d]["align"])
        k["r6h_d%d_bge_align_before_T" % d] = "; ".join("%s %s" % (x["id"], x["fate"]) for x in hs[d]["bge"]
                                                        if x["before_T"]) or "none"
    k["r6h_draws_with_pcfetch"] = sum(1 for d in RQ3_DRAWS if hs[d]["pcf"])
    k["r6h_pcfetch_contributors"] = "; ".join(
        "%d: %s" % (d, ", ".join(sorted(set(e["case"].upper() for e in hs[d]["pcf"])))) for d in RQ3_DRAWS)
    return k


# ------------------------------------------------------------ rq6-cti-alignment

PC_SIGNAL = "wrapper.uut.cpu.gen_debug.debug.pc"
CTI_A_DRAWS = [22, 23, 24, 31, 32, 33, 34, 35]
CTI_B_DRAWS = [22, 23, 24]


def bh_bge_dir(n_root, d):
    if d >= 31:
        return os.path.join(n_root, "stage-3/tools-global/q/roots/bge-%d/client/cells/a8q-g-bge-%d" % (d, d))
    return global_cell_dir(n_root, "bge", d)


def cti_rounds(cdir):
    rounds = []
    k = 1
    while True:
        nm = "h" if k == 1 else "h%d" % k
        rq = os.path.join(cdir, nm + "-request.json")
        if not os.path.isfile(rq):
            break
        req = load_json(rq)
        frames = need(need(need(req, "context", rq), "trace", rq), "frames", rq)
        pcs = []
        for f in frames:
            v = (f.get("dut_internal") or {}).get(PC_SIGNAL)
            if not isinstance(v, str) or not re.match(r"^[01]+$", v):
                raise RecordError("%s: frame without a binary value of %s" % (rq, PC_SIGNAL))
            pcs.append(v)
        rs = os.path.join(cdir, nm + "-response.json")
        cands = load_json(rs).get("candidates") if os.path.isfile(rs) else None
        al = [{"id": c["id"], "fate": candidate_fate(cdir, k, c["id"])}
              for c in (cands or []) if states_alignment(c.get("expression") or "")]
        rounds.append({"round": k, "aligned": pcs[0][-2:] == "00", "pc_low": pcs[0][-2:],
                       "all_frames_same": len(set(p[-2:] for p in pcs)) == 1,
                       "answered": bool(cands), "response": cands is not None, "align": al})
        k += 1
    if not rounds:
        raise RecordError("%s: no helper request" % cdir)
    return rounds


def collect_cti(n_root, a_draws=CTI_A_DRAWS, b_draws=CTI_B_DRAWS):
    a = {d: cti_rounds(bh_bge_dir(n_root, d)) for d in a_draws}
    b = {d: cti_rounds(os.path.join(n_root, "stage-2/p2/cells/s2c-d%d-bge" % d)) for d in b_draws}
    return {"a": a, "b": b}


def cti_counts(units):
    out = {}
    for name, sel in (("first", lambda r: r["round"] == 1), ("later", lambda r: r["round"] > 1)):
        rs = [r for v in units.values() for r in v if sel(r)]
        mis = [r for r in rs if not r["aligned"]]
        out[name] = {"rounds": len(rs), "misaligned": len(mis),
                     "answered": sum(r["answered"] for r in rs),
                     "answered_misaligned": sum(r["answered"] for r in mis),
                     "states_align": sum(1 for r in rs if r["align"]),
                     "states_align_misaligned": sum(1 for r in mis if r["align"]),
                     "align_fates": [a["fate"] for r in rs for a in r["align"]]}
    return out


def render_cti(cti):
    lines = ["**What the LLM was shown and what it answered, BGE, per helper round** (CTI PC = the two low bits of "
             "the monitored PC in the CTI's first frame)", ""]
    for part, title in (("a", "(a) BH alone, no pool: draws 22–24 (main table) and 31–35 (four rounds)"),
                        ("b", "(b) BH-S+ (schedule C), pool assumed: draws 22–24")):
        lines += ["**%s**" % title, "", "| Draw | Round | CTI PC[1:0] | Word aligned | Answered | "
                  "Candidates stating alignment (fate) |", "|---|---|---|---|---|---|"]
        for d, rs in sorted(cti[part].items()):
            for r in rs:
                lines.append("| %d | %d | %s%s | %s | %s | %s |" % (
                    d, r["round"], r["pc_low"], "" if r["all_frames_same"] else " (frames differ)",
                    "yes" if r["aligned"] else "no",
                    "yes" if r["answered"] else ("empty answer" if r["response"] else "no response"),
                    ", ".join("`%s` (%s)" % (a["id"], a["fate"]) for a in r["align"]) or "none"))
        c = cti_counts(cti[part])
        lines += ["", "| %s | Rounds | Misaligned CTI | Answered | Answered, misaligned | States alignment | "
                  "States alignment, misaligned CTI | Fates |" % part, "|---|---|---|---|---|---|---|---|"]
        for nm in ("first", "later"):
            x = c[nm]
            lines.append("| %s | %d | %d | %d | %d | %d | %d | %s |" % (
                "Round 1" if nm == "first" else "Later rounds", x["rounds"], x["misaligned"], x["answered"],
                x["answered_misaligned"], x["states_align"], x["states_align_misaligned"],
                ", ".join(x["align_fates"]) or "—"))
        lines.append("")
    lines += ["Notes.", "",
              "- Records: for each round k, the request the LLM was shown (`h-request.json` for round 1, "
              "`h<k>-request.json` after) and its answer (`h-response.json`, `h<k>-response.json`), in the cells "
              "`stage-1/tools-global/roots/bge-<d>/client/cells/a8-g-bge-<d>/` (draws 22–24), "
              "`stage-3/tools-global/q/roots/bge-<d>/client/cells/a8q-g-bge-<d>/` (draws 31–35) and "
              "`stage-2/p2/cells/s2c-d<d>-bge/` (BH-S+). A round exists when its request file exists.",
              "- Word aligned: in the request's CTI (`context.trace.frames`), frame 0 (the first prefix frame, the "
              "state the induction step starts from), the value of `%s` has its two low bits 00. \"(frames differ)\" "
              "marks a CTI whose later frames have other low bits." % PC_SIGNAL,
              "- Answered: the response file holds at least one candidate (\"empty answer\": a response with none).",
              "- States alignment: a candidate expression constrains the two low bits of a signal whose name contains "
              "`pc` or `adr` (`[1:0]`, bit 0 or 1, `& 3`, `% 4`), the rule of `rq6-pool-cost.md`. On every "
              "candidate in this table a stricter rule (those bits compared with zero) gives the same result.",
              "- Fate: the verdict of the candidate's own helper proof on the full design (`calls/*-<prefix>h-proof-"
              "<id>.out`, prefix none / `child-` / `ag<k>-` for round 1 / 2 / k; certified = `proved_global`, "
              "refuted = `refuted_global`, pending = `pending_global`), else the round's gate record.",
              "- Draws 25–27 are available in the code (`collect_cti(a_draws=..., b_draws=...)`) and are not in this "
              "table."]
    return "\n".join(lines) + "\n"


def cti_keys(cti):
    k = {}
    for part in ("a", "b"):
        c = cti_counts(cti[part])
        for nm in ("first", "later"):
            x = c[nm]
            pre = "r6c_%s_%s" % (part, nm)
            k[pre + "_rounds"] = x["rounds"]
            k[pre + "_misaligned"] = x["misaligned"]
            k[pre + "_answered_misaligned"] = x["answered_misaligned"]
            k[pre + "_states_align"] = x["states_align"]
            k[pre + "_states_align_misaligned"] = x["states_align_misaligned"]
    return k


# ------------------------------------------------------------ rq4-cut-same-six

X_CELL_RE = re.compile(r"^rx-(bc|m1r)-([a-z]+)-(rcasf|rcasfs-[a-z]+)-(\d+)$")


def audit_x_cell(stage_x, cid):
    rpath = os.path.join(stage_x, "runs", cid, "result.json")
    r = load_json(rpath)
    calls = need(need(r, "native_calls", rpath), "calls", rpath)
    jobs = [c.get("engine_jobs") for c in calls]
    fpath = os.path.join(stage_x, "cells", cid, "fresh.json")
    f = load_json(fpath)
    fin = need(f, "final", fpath)
    rep = fin.get("report") or {}
    width = ((rep.get("parts") or {}).get("cut") or {}).get("width")
    return {"cell": cid, "calls": len(calls), "flag2": r["native_calls"].get("all_engine_jobs_2"), "jobs8": sum(1 for j in jobs if j == 8),
            "jobs_other": [j for j in jobs if j is not None and j != 8], "jobs_missing": sum(1 for j in jobs if j is None),
            "final_label": fin.get("label"), "final_jobs": fin.get("final_engine_jobs"),
            "final_width": None if width is None else {"problems": width.get("problems"),
                                                       "readback": width.get("readback")}}


def collect_same_six(n_root, w_root, cut):
    stage_x = os.path.join(w_root, "boundary-rfram-2026-12-01/stage-x")
    cells = sorted(c for c in os.listdir(os.path.join(stage_x, "cells")) if X_CELL_RE.match(c))
    audits = [audit_x_cell(stage_x, c) for c in cells]
    data = cut["data"]
    counted = set()
    for arm in ("bc", "m1r"):
        for ins in INSTRUCTIONS:
            sid, gid = _x_cell_ids(ins, arm)
            counted.update([x for x in (sid, gid) if x])
    missing = sorted(counted - set(cells))
    if missing:
        raise RecordError("stage-x cells used in rq4-cut are missing: %s" % missing)
    out = {"cells": cells, "audits": audits, "counted": counted}
    for arm in ("BC", "M1"):
        c1 = [sum(1 for ins in SIX_SCRATCH for p in PROPS if data[arm][ins]["cut1"][j][p] is not None)
              for j in range(3)]
        sc = sum(1 for ins in SIX_SCRATCH for p in PROPS if data[arm][ins]["scratch"][p] is not None)
        c1all = [sum(1 for ins in INSTRUCTIONS for p in PROPS if data[arm][ins]["cut1"][j][p] is not None)
                 for j in range(3)]
        gv = sum(1 for ins in INSTRUCTIONS for p in PROPS if data[arm][ins]["given"][p] is not None)
        out[arm] = {"cut1_six": c1, "scratch_six": sc, "cut1_all": c1all, "given_all": gv,
                    "per_ins": {ins: {"cut1": [sum(1 for p in PROPS if data[arm][ins]["cut1"][j][p] is not None)
                                               for j in range(3)],
                                      "scratch": sum(1 for p in PROPS if data[arm][ins]["scratch"][p] is not None)}
                                for ins in SIX_SCRATCH}}
    return out


def render_same_six(s6):
    lines = ["**The two cuts on the same six instructions** (ADD, XORI, SRAI, JALR, SW, BGE; properties proved "
             "inside 1,800 s)", "",
             "| Method | Cut 1, draws 41 / 42 / 43 (of 12 each) | Cut 1, three draws (of 36) | Cut 2 from scratch "
             "(of 12, one draw) | Reference: Cut 1, all nine (of 18 per draw) | Reference: Cut 2 contract given, all "
             "nine (of 18, one draw) |", "|---|---|---|---|---|---|"]
    for arm in ("BC", "M1"):
        x = s6[arm]
        lines.append("| %s | %s | %d | %d | %s | %d |" % (arm, " / ".join(map(str, x["cut1_six"])), sum(x["cut1_six"]),
                                                          x["scratch_six"], " / ".join(map(str, x["cut1_all"])),
                                                          x["given_all"]))
    lines += ["", "**Per instruction** (properties proved of 2)", "",
              "| Instruction | BC, Cut 1 | BC, Cut 2 from scratch | M1, Cut 1 | M1, Cut 2 from scratch |",
              "|---|---|---|---|---|"]
    for ins in SIX_SCRATCH:
        lines.append("| %s | %s | %d | %s | %d |" % (
            ins.upper(), " / ".join(map(str, s6["BC"]["per_ins"][ins]["cut1"])), s6["BC"]["per_ins"][ins]["scratch"],
            " / ".join(map(str, s6["M1"]["per_ins"][ins]["cut1"])), s6["M1"]["per_ins"][ins]["scratch"]))
    # cell inventory
    inv = {}
    for c in s6["cells"]:
        m = X_CELL_RE.match(c)
        cond = "from scratch" if m.group(3) == "rcasf" else "contract given"
        inv.setdefault((cond, m.group(1)), []).append(c)
    au_all = s6["audits"]
    au = [a for a in au_all if a["cell"] in s6["counted"]]
    not_counted = [a for a in au_all if a["cell"] not in s6["counted"]]
    flags = sorted(set(str(a["flag2"]) for a in au_all))
    n_calls = sum(a["calls"] for a in au)
    n8 = sum(a["jobs8"] for a in au)
    other = [(a["cell"], a["jobs_other"]) for a in au if a["jobs_other"]]
    missing = [(a["cell"], a["jobs_missing"]) for a in au if a["jobs_missing"]]
    fin_ok = [a for a in au if a["final_width"] is not None and a["final_width"]["problems"] == []
              and all(str(x.get("max_jobs")) == "8" for side in ("start", "end")
                      for x in (a["final_width"]["readback"] or {}).get(side) or [])
              and (a["final_width"]["readback"] or {}).get("start") and (a["final_width"]["readback"] or {}).get("end")]
    no_final_width = [a["cell"] + " (final: %s)" % a["final_label"] for a in au if a["final_width"] is None]
    statement = (n8 == n_calls and not other and not missing and len(fin_ok) == len(au))
    lines += ["", "Notes.", "",
              "- Cut 1: stage-4 records as in `rq4-cut.md` (draws 41–43, registered repeat in place of draw 43 where "
              "stage 4 registered one). Cut 2: the December 2 cells under `boundary-rfram-2026-12-01/stage-x/cells/` "
              "used in `rq4-cut.md` (from scratch: `rcasf`, ADD draw 2; contract given: `rcasfs-bge`, BGE "
              "`rcasfs-add`).",
              "- Cut 2 cells on record with these two variants: %s. ADD from scratch has two draws; draw 1 ended in "
              "an infrastructure failure of its final and is not counted. Every other Cut 2 cell has one draw. "
              "Earlier development variants of the from-scratch loop (`r`, `rc`, `rca`, `rcas`) and the ten-round "
              "diagnostic (`-n10`) are not counted." % "; ".join(
                  "%s, %s: %d (%s)" % (cond, "BC" if arm == "bc" else "M1", len(v), ", ".join(v))
                  for (cond, arm), v in sorted(inv.items())),
              "- Engine-setting audit of the %d cells counted above (from scratch 12, contract given 18). Learning: "
              "`runs/<cell>/result.json`, `native_calls.calls[].engine_jobs` — %d calls, %d read 8%s%s. (The same "
              "block carries a field named `all_engine_jobs_2`, values %s over all %d cells on record; its name does "
              "not describe the per-call values and it is not used here.) Final: `cells/<cell>/fresh.json`, "
              "`final.report.parts.cut.width` (`problems` and the native read-back `readback.start / end[].max_jobs`) "
              "— %d of %d cells with no problem and read-back 8 at start and end%s. Model turns are not Jasper calls "
              "and carry no engine setting. The two uncounted ADD draw-1 cells (%s) have learning calls at 8 "
              "(%d calls) and no final width record (their final failed)." % (
                  len(au), n_calls, n8,
                  "" if not other else "; other values: %s" % other,
                  "" if not missing else "; no value stored: %s" % missing,
                  " / ".join(flags), len(au_all), len(fin_ok), len(au),
                  "" if not no_final_width else "; no width record stored for %s" % ", ".join(no_final_width),
                  ", ".join(a["cell"] for a in not_counted), sum(a["jobs8"] for a in not_counted)),
              "- %s" % ("Statement supported by these fields: every learning call of every counted cell reads "
                        "engine_jobs 8 and no final reports a width problem." if statement else
                        "The statement \"every learning call of every cell reads engine_jobs 8 and no final reports a "
                        "width problem\" is NOT fully supported; see the audit above.")]
    return "\n".join(lines) + "\n", statement


def same_six_keys(s6, statement):
    k = {}
    for arm in ("BC", "M1"):
        x = s6[arm]
        a = arm.lower()
        k["c6_%s_cut1_six_per_draw" % a] = " / ".join(map(str, x["cut1_six"]))
        k["c6_%s_cut1_six_of_36" % a] = sum(x["cut1_six"])
        k["c6_%s_scratch_six_of_12" % a] = x["scratch_six"]
    k["c6_engine_audit"] = "supported" if statement else "not supported"
    return k


def build2(n_root, w_root, rq1, stage4, rq4, rq1_text, cfnote):
    """Second set of paper tables: ({name: markdown}, keys, summary)."""
    mg = collect_main_groups(rq1, stage4, rq4, rq1_text)
    pc = collect_pool_cost(n_root)
    th = collect_three(rq4, pc)
    hs = collect_helper_source(n_root)
    cti = collect_cti(n_root)
    cut = collect_cut(n_root, w_root, stage4)
    s6 = collect_same_six(n_root, w_root, cut)
    s6_text, statement = render_same_six(s6)
    tables = {"paper-main-groups": render_main_groups(mg, cfnote), "rq6-three-draws": render_three(th, cfnote),
              "rq6-helper-source": render_helper_source(hs), "rq6-cti-alignment": render_cti(cti),
              "rq4-cut-same-six": s6_text}
    keys = {}
    for part in (main_group_keys(mg), three_keys(th), helper_source_keys(hs), cti_keys(cti),
                 same_six_keys(s6, statement)):
        overlap = set(part) & set(keys)
        if overlap:
            raise RecordError("paper keys defined twice: %s" % sorted(overlap))
        keys.update(part)
    summary = {"main_groups_check": mg["check"], "three_later": {str(d): th["draws"][d]["later"] for d in RQ3_DRAWS},
               "cti_counts": {p: cti_counts(cti[p]) for p in ("a", "b")}, "x_audit": s6["audits"]}
    return tables, keys, summary
