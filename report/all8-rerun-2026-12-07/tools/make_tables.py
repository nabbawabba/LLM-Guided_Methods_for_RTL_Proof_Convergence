#!/usr/bin/env python3
"""Rerunnable table generator for the all-8 rerun report (stdlib only).

Reads the records under all8-rerun-2026-12-07/ and boundary-rfram-2026-12-01/ (read-only) and writes markdown
tables plus summary.json to tables/ next to tools/, and REPORT.md from REPORT.template.md (next to tables/, or in
tools/).

    python3 -I <tools>/make_tables.py [--root ROOT] [--out DIR] [--layout local|repo] [--with-stage4]

ROOT is the directory that holds all8-rerun-2026-12-07/ and boundary-rfram-2026-12-01/: by default the workspace
two levels above this file, or experiments/ of the repository when the tools sit in
report/all8-rerun-2026-12-07/tools/. --layout repo writes the paths in notes and REPORT.md as they resolve in the
repository (experiments/..., report/REPORT.md for the December 3 report).

Refuses (exit 2) when a required record is missing or malformed. "Not proved"
only comes from an explicit null / uncredited value in a well-formed record.
Nothing here imports or executes anything from the experiment trees.
"""

import argparse
import glob
import json
import os
import re
import sys

CLOCK_LIMIT = 1800.0
INSTRUCTIONS = ["add", "xori", "srai", "jalr", "sw", "bge", "andi", "sb", "slt"]  # old Table 1 order
PROPS = ["rd", "pc"]
RQ1_DRAWS = [22, 23, 24]
RQ4_DRAWS = [22, 23, 24]
QUEUE_NOTE_SECONDS = 30.0
LATER_MARGIN = 300.0
DASH = "—"


class RecordError(Exception):
    pass


RECORDS = "all8-rerun-2026-12-07"


def default_root(here):
    """Records root: the workspace two levels above the tools, or <repository>/experiments when the tools sit in
    <repository>/report/all8-rerun-2026-12-07/tools."""
    cands = [os.path.dirname(os.path.dirname(here)),
             os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(here))), "experiments")]
    for c in cands:
        if os.path.isdir(os.path.join(c, RECORDS, "stage-4", "checks")):  # not the report directory of that name
            return c
    return cands[0]


def record_path(n_root, stored):
    """A file path stored inside a record, resolved under this records root: only the part after the last
    `all8-rerun-2026-12-07/` component is used (the stored prefix is a workspace or site path). None if absent."""
    if not stored:
        return None
    s = str(stored).replace("\\", "/")
    key = "/%s/" % RECORDS
    i = s.rfind(key)
    if i < 0:
        raise RecordError("stored path %r is not under %s/" % (stored, RECORDS))
    return os.path.join(n_root, *s[i + len(key):].split("/"))


# ----------------------------------------------------------------- conditional finals (report rule)

CFINAL_VERDICT = re.compile(r'The property "[^"]*\.o_(rd|pc)_wdata_match" was (\w+) in ')
CFINAL_RULE = ("Conditional finals: a property credited in a conditional final (stage `cfinal-bh` or `cfinal-m2`) is "
               "credited at its verdict stamp on the case clock, as the stage-2 protocol does for every other final: "
               "the final's `branches.<bh|m2>.cfinal.dispatch_t` in the unit's cell.json + (t of the last verdict line "
               "of the property − t of the `wrapper_start` line) in "
               "`stage-1/global/<unit>/stamps/a8-g-<unit>-cfinal-<bh|m2>.jsonl`. The stage tools stored the call end "
               "for these calls; the generator applies the stamp and changes no record.")


def whole(x):
    return None if x is None else int(float(x) + 0.5)


def cfinal_corrections(n_root):
    """Report rule for conditional finals, draws 22-27 (the unit each draw uses).

    Returns {(arm, draw, ins, prop): {"unit", "stage", "stored", "stamp", "stamp_file"}}: `stored` is the call end
    that cell.json (and, for BH, `bh_alone` of d<d>-p2list.json) holds; `stamp` the verdict stamp on the case clock."""
    out = {}
    for d in RQ4_SIX_DRAWS:
        ppath = os.path.join(n_root, "stage-2/pools/d%d-p2list.json" % d)
        p2 = load_json(ppath)
        subs = {s["case"]: s["used_root"] for s in p2.get("substitutions") or []}
        for ins in INSTRUCTIONS:
            unit = subs.get(ins, "%s-%d" % (ins, d))
            cpath = os.path.join(n_root, "stage-1/tools-global/roots/%s/client/cells/a8-g-%s/cell.json" % (unit, unit))
            cell = load_json(cpath)
            arms = (cell.get("pair") or {}).get("arms") or {}
            for arm in ("bh", "m2"):
                cr = (arms.get(arm) or {}).get("credited") or {}
                for p in PROPS:
                    c = cr.get(p)
                    if not isinstance(c, dict) or not str(c.get("stage", "")).startswith("cfinal"):
                        continue
                    if c["stage"] != "cfinal-" + arm:
                        raise RecordError("%s: %s credit at stage %s" % (cpath, arm, c["stage"]))
                    spath = os.path.join(n_root, "stage-1/global/%s/stamps/a8-g-%s-cfinal-%s.jsonl" % (unit, unit, arm))
                    if not os.path.isfile(spath):
                        raise RecordError("missing record: %s" % spath)
                    with open(spath) as f:
                        rows = [json.loads(l) for l in f if l.strip()]
                    ws = [r for r in rows if r.get("event") == "wrapper_start"]
                    vs = [(r, m) for r in rows if r.get("event") == "log"
                          for m in [CFINAL_VERDICT.search(str(r.get("line", "")))] if m and m.group(1) == p]
                    if len(ws) != 1 or not vs or vs[-1][1].group(2) != "proven":
                        raise RecordError("%s: no single wrapper_start or no proven verdict for %s" % (spath, p))
                    disp = cell["branches"][arm]["cfinal"]["dispatch_t"]
                    stamp = float(disp) + (float(vs[-1][0]["t"]) - float(ws[0]["t"]))
                    stored = float(c["t"])
                    if not 0 <= stamp <= stored:
                        raise RecordError("%s: stamp %.3f outside [0, call end %.3f]" % (spath, stamp, stored))
                    if arm == "bh":
                        e = (p2.get("bh_alone") or {}).get(ins) or {}
                        if e.get(p) is None or abs(float(e[p]) - stored) > 0.0005 + 1e-9:
                            raise RecordError("%s: bh_alone.%s.%s %r is not the stored call end %.3f" % (
                                ppath, ins, p, e.get(p), stored))
                    out[(arm, d, ins, p)] = {"unit": unit, "stage": c["stage"], "stored": stored, "stamp": stamp,
                                             "stamp_file": os.path.relpath(spath, n_root)}
    return out


def cfinal_note(cf, draws, arms=("bh", "m2")):
    """Notes bullet: the rule and every corrected call of the given draws and arms (stamp and stored call end)."""
    items = [(k, v) for k, v in sorted(cf.items(), key=lambda kv: (kv[0][1], kv[0][2], kv[0][0], kv[0][3]))
             if k[1] in draws and k[0] in arms]
    if not items:
        return []
    calls = "; ".join("%s %s %s (`%s`): stamp {:,.1f} s, stored call end {:,.1f} s".format(v["stamp"], v["stored"]) % (
        "BH" if arm == "bh" else "M2", v["unit"], p.upper(), v["stage"])
        for (arm, d, ins, p), v in items)
    return ["- %s Calls: %s." % (CFINAL_RULE, calls)]


T_COL_RE = re.compile(r"T = (\d+)")


def apply_cfinal_rq4(parsed, d, cf):
    """Apply the conditional-final rule to one parsed stage-2 draw table (in place).

    BH alone = the stamp. BH-S / BH-S+ at T follow their registered credit rule with the corrected own BH time: the
    own time if <= T (a cell that held the stored own time is checked first), else the stored session / learning
    value, which is unchanged (the stored call end was above T too). Summary rows move by the change of the
    recomputed counts and totals. Returns [(ins, prop, column, old, new)]."""
    hdr = parsed["header"]
    before = recompute_rq4(parsed)
    changes = []
    for (arm, dd, ins, p), c in sorted(cf.items()):
        if arm != "bh" or dd != d:
            continue
        row = parsed["rows"][(ins, p)]
        sw, nw = whole(c["stored"]), whole(c["stamp"])
        for j, col in enumerate(hdr):
            old = row[j]
            if col == "BH alone":
                if old[0] != sw:
                    raise RecordError("d%d %s %s BH alone: table %r, stored call end %s" % (d, ins, p, old[0], sw))
                new = (nw, False)
            else:
                m = T_COL_RE.search(col)
                if not m:
                    raise RecordError("d%d: column %r has no T" % (d, col))
                T = int(m.group(1))
                if c["stored"] <= T and old[0] != sw:
                    raise RecordError("d%d %s %s %s: table %r, own BH time %s" % (d, ins, p, col, old[0], sw))
                new = (nw, False) if c["stamp"] <= T else old
            if new != old:
                row[j] = new
                changes.append((ins, p, col, old[0], new[0]))
    after = recompute_rq4(parsed)
    for j in range(len(hdr)):
        parsed["summary"][PROVED_KEY_][j] += after[j][0] - before[j][0]
        parsed["summary"][TOTAL_KEY_][j] += after[j][1] - before[j][1]
    parsed.setdefault("cfinal_changes", []).extend(changes)
    return changes


def cfinal_rq4_notes(tables, cf, draws):
    """The rule, the corrected BH calls, and every cell of the stage-2 draw tables it changed."""
    out = cfinal_note(cf or {}, draws, ("bh",))
    if not out:
        return out
    ch = ["d%d %s %s %s: %s -> %s" % (d, ins.upper(), p.upper(), col, fmt_sec(o), fmt_sec(n))
          for d in draws if d in tables for ins, p, col, o, n in tables[d].get("cfinal_changes", [])]
    out.append("- Cells changed from the stage-2 draw tables by that rule (BH-S and BH-S+ use the corrected own BH "
               "time when it is <= T, else their stored session or learning time; the summary rows move with the "
               "cells): %s." % ("; ".join(ch) or "none"))
    return out


PROVED_KEY_ = "Proved (of 18)"
TOTAL_KEY_ = "Total time of the nine instructions (s)"


# Paths and references as they read in the repository (--layout repo). Applied, in order, to every generated
# markdown file; afterwards none of LOCAL_ONLY may remain.
REPO_LITERAL = [
    ("`report-2026-12-03/`", "`report/REPORT.md`"),
    (", `oldgap-2026-12-08/RESULTS.md`)", ")"),
    ("`REPORT.template.md`", "`tools/REPORT.template.md`"),
    ("`all8-rerun-2026-12-07/", "`experiments/all8-rerun-2026-12-07/"),
    ("`boundary-rfram-2026-12-01/", "`experiments/boundary-rfram-2026-12-01/"),
]
REPO_DEC3 = (re.compile(r"report-2026-12-03(?![/\w-])"), "the December 3 report (`report/REPORT.md`)")
REPO_BARE_STAGE = re.compile(r"`(stage-[0-9][^`]*)`")
LOCAL_ONLY = ("report-2026-12-03", "oldgap-", "/home/", "/Users/", "report-all8-2026-12-07")


def to_repo_layout(text, name):
    """The repository version of one generated markdown file. Backticked paths that start with `stage-<n>` are
    relative to all8-rerun-2026-12-07/ and get the experiments/ prefix, except on a line that states its own base
    ("relative to `...`")."""
    for a, b in REPO_LITERAL:
        text = text.replace(a, b)
    text = REPO_DEC3[0].sub(REPO_DEC3[1], text)
    out = []
    for line in text.split("\n"):
        if "relative to `" not in line:
            line = REPO_BARE_STAGE.sub(lambda m: "`experiments/%s/%s`" % (RECORDS, m.group(1)), line)
        out.append(line)
    text = "\n".join(out)
    left = [t for t in LOCAL_ONLY if t in text]
    if left:
        raise RecordError("%s: workspace-only references left in the repository layout: %s" % (name, left))
    return text


# ----------------------------------------------------------------- formatting

def fmt_sec(x):
    """Whole seconds, half up, thousands separator (old report style)."""
    if x is None:
        return DASH
    return "{:,}".format(int(float(x) + 0.5))


def triple(values):
    return " / ".join(values)


# ----------------------------------------------------------------- loaders

def load_json(path):
    if not os.path.isfile(path):
        raise RecordError("missing record: %s" % path)
    try:
        with open(path) as f:
            return json.load(f)
    except ValueError as e:
        raise RecordError("malformed JSON in %s: %s" % (path, e))


def bh_times(p2list, ins, path):
    """BH seconds per prop from a d<d>-p2list.json object; None = not proved."""
    bh = p2list.get("bh_alone")
    if not isinstance(bh, dict) or ins not in bh:
        raise RecordError("%s: no bh_alone entry for %s" % (path, ins))
    e = bh[ins]
    if e.get("technically_valid") is not True:
        raise RecordError("%s: bh_alone.%s not technically_valid" % (path, ins))
    out = {}
    for p in PROPS:
        if p not in e:
            raise RecordError("%s: bh_alone.%s has no key %r" % (path, ins, p))
        v = e[p]
        if v is not None and not isinstance(v, (int, float)):
            raise RecordError("%s: bh_alone.%s.%s not a number: %r" % (path, ins, p, v))
        out[p] = None if v is None or v > CLOCK_LIMIT else float(v)
    return out


def m3_times(audit, path):
    """M3 seconds per prop from an m2c audit.json object; None = not proved."""
    rec = audit.get("recomputed")
    if not isinstance(rec, dict) or not isinstance(rec.get("credit"), dict):
        raise RecordError("%s: no recomputed.credit" % path)
    if audit.get("ok") is not True:
        raise RecordError("%s: audit ok is not true (problems: %r)" % (path, audit.get("problems")))
    credit = rec["credit"]
    out = {}
    for p in PROPS:
        if p not in credit:
            raise RecordError("%s: credit has no key %r" % (path, p))
        v = credit[p]
        if v is None:
            out[p] = None
            continue
        if isinstance(v, (int, float)):
            sec = float(v)
        elif isinstance(v, dict):
            if "offset_seconds" not in v and "credited" not in v:
                raise RecordError("%s: credit.%s has neither offset_seconds nor credited" % (path, p))
            if v.get("credited") is False or v.get("offset_seconds") is None:
                out[p] = None
                continue
            sec = v["offset_seconds"]
            if not isinstance(sec, (int, float)):
                raise RecordError("%s: credit.%s.offset_seconds not a number" % (path, p))
            sec = float(sec)
        else:
            raise RecordError("%s: credit.%s has unexpected type %s" % (path, p, type(v).__name__))
        out[p] = sec if sec <= CLOCK_LIMIT else None
    return out


def unit_files(n_root, ins, d):
    """Per-unit records searched for native-call queue times (no preflight cells)."""
    pats = [
        "stage-1/tools-global/roots/%s-%d/client/cells/a8-g-%s-%d/**" % (ins, d, ins, d),
        "stage-1/con/runs/a8-c-%s-%d/**" % (ins, d),
        "stage-1/m2c/cells/a8-m2c-%s-%d/**" % (ins, d),
    ]
    out = []
    for pat in pats:
        for f in glob.glob(os.path.join(n_root, pat), recursive=True):
            if os.path.isfile(f) and (f.endswith(".json") or f.endswith(".jsonl")):
                out.append(f)
    return sorted(out)


def queue_notes(n_root, ins, d):
    """Distinct native calls with queue_seconds > 30 (deduplicated by run_id / value)."""
    seen = {}
    for f in unit_files(n_root, ins, d):
        try:
            with open(f) as fh:
                objs = [json.loads(l) for l in fh if l.strip()] if f.endswith(".jsonl") else [json.load(fh)]
        except ValueError as e:
            raise RecordError("malformed JSON in %s: %s" % (f, e))
        for o in objs:
            for _, v in _walk_calls(o):
                q = v.get("queue_seconds")
                if isinstance(q, (int, float)) and q > QUEUE_NOTE_SECONDS:
                    rid = v.get("run_id") or ("%s:%.3f" % (f, q))
                    if rid not in seen:
                        seen[rid] = {"queue_seconds": q, "label": v.get("label") or v.get("kind") or v.get("purpose"),
                                     "run_id": v.get("run_id"),
                                     "file": os.path.relpath(f, n_root)}
    return sorted(seen.values(), key=lambda r: r["queue_seconds"])


def _walk_calls(obj):
    """Yield (path, dict) for every dict that directly carries queue_seconds."""
    if isinstance(obj, dict):
        if "queue_seconds" in obj:
            yield "", obj
        for v in obj.values():
            for r in _walk_calls(v):
                yield r
    elif isinstance(obj, list):
        for v in obj:
            for r in _walk_calls(v):
                yield r


def fork_classification(n_root, ins, d):
    path = os.path.join(n_root, "stage-1/tools-global/roots/%s-%d/client/cells/a8-g-%s-%d/cell.json" % (ins, d, ins, d))
    cell = load_json(path)
    pair = cell.get("pair")
    if not isinstance(pair, dict) or not pair.get("classification"):
        raise RecordError("%s: no pair.classification" % path)
    return pair["classification"]


# ----------------------------------------------------------------- stage 4

STAGE4_DRAWS = [41, 42, 43]
STAGE4_KINDS = {"B0": "b0", "BC": "bc", "M1": "m1r"}
STAGE4_METHODS = ["B0", "BC", "M1"]
REPEAT_OFFSET = 10  # a technical repeat of draw d is draw d + 10


def parse_stage4_record(rec, cell_id, path):
    """One stage-4 check record -> {"status": "valid"|"invalid", "rd", "pc", "problems"}; malformed raises."""
    if not isinstance(rec, dict):
        raise RecordError("%s: not a JSON object" % path)
    for key in ("cell", "kind", "case", "draw", "problems", "credit_seconds", "valid"):
        if key not in rec:
            raise RecordError("%s: missing key %r" % (path, key))
    kind, case, draw = cell_id.split("-")[1], cell_id.split("-")[2], int(cell_id.split("-")[3])
    if rec["cell"] != cell_id or rec["kind"] != kind or rec["case"] != case or rec["draw"] != draw:
        raise RecordError("%s: cell / kind / case / draw (%r %r %r %r) do not match %s"
                          % (path, rec["cell"], rec["kind"], rec["case"], rec["draw"], cell_id))
    if not isinstance(rec["valid"], bool):
        raise RecordError("%s: valid is not a boolean" % path)
    vr = rec.get("valid_reading")
    reading_note = None
    if isinstance(vr, str):
        # one record (a8-m1r-sb-42) carries a text reading, e.g. "valid (no final needed)"
        if vr == "valid" or vr.startswith("valid "):
            vr, reading_note = True, rec["valid_reading"]
        elif vr == "invalid" or vr.startswith("invalid "):
            vr, reading_note = False, rec["valid_reading"]
        else:
            raise RecordError("%s: valid_reading text %r is neither 'valid ...' nor 'invalid ...'" % (path, vr))
    elif not isinstance(vr, (bool, type(None))):
        raise RecordError("%s: valid_reading is not a boolean" % path)
    if not isinstance(rec["problems"], list):
        raise RecordError("%s: problems is not a list" % path)
    cs = rec["credit_seconds"]
    if not isinstance(cs, dict):
        raise RecordError("%s: credit_seconds is not an object" % path)
    out = {"problems": rec["problems"]}
    for p in PROPS:
        if p not in cs:
            raise RecordError("%s: credit_seconds has no %r" % (path, p))
        v = cs[p]
        if v is not None and (isinstance(v, bool) or not isinstance(v, (int, float))):
            raise RecordError("%s: credit_seconds.%s not a number: %r" % (path, p, v))
        out[p] = None if v is None or v > CLOCK_LIMIT else float(v)
    valid = rec["valid"] and vr is not False
    out["status"] = "valid" if valid else "invalid"
    if reading_note is not None:
        out["reading_note"] = reading_note
    return out


def load_stage4(n_root):
    """Stage 4 (draws 41-43): {"B0"|"BC"|"M1": {draw: {ins: entry}}}, entry status valid / invalid / pending.

    Records: stage-4/checks/a8-<b0|bc|m1r>-<case>-<draw>.json. A missing record is `pending`.
    """
    cdir = os.path.join(n_root, "stage-4/checks")
    if not os.path.isdir(cdir):
        raise RecordError("missing stage-4 checks directory: %s" % cdir)
    out = {}
    for m in STAGE4_METHODS:
        out[m] = {}
        for d in STAGE4_DRAWS:
            out[m][d] = {}
            for ins in INSTRUCTIONS:
                cid = "a8-%s-%s-%d" % (STAGE4_KINDS[m], ins, d)
                path = os.path.join(cdir, cid + ".json")
                if os.path.exists(path):
                    e = parse_stage4_record(load_json(path), cid, path)
                else:
                    e = {"status": "pending", "rd": None, "pc": None, "problems": []}
                # technical repeat: draw d+10, registered under stage-4/repeat-registered/<cell id>
                rd_ = d + REPEAT_OFFSET
                rid = "a8-%s-%s-%d" % (STAGE4_KINDS[m], ins, rd_)
                rpath = os.path.join(cdir, rid + ".json")
                registered = os.path.exists(os.path.join(n_root, "stage-4/repeat-registered", rid))
                if os.path.exists(rpath) and not registered:
                    raise RecordError("%s: repeat record without a registration file (unregistered repeat)" % rpath)
                if registered and e["status"] != "invalid":
                    raise RecordError("%s is registered as a repeat, but %s is %s, not invalid"
                                      % (rid, cid, e["status"]))
                if registered:
                    info = {"draw": rd_, "cell": rid, "of": cid,
                            "first_problem": str(e["problems"][0]) if e["problems"] else "no problem listed"}
                    if os.path.exists(rpath):
                        e = parse_stage4_record(load_json(rpath), rid, rpath)
                    else:
                        e = {"status": "pending", "rd": None, "pc": None, "problems": []}
                    e["repeat"] = info
                out[m][d][ins] = e
    return out


def stage4_draw_complete(stage4, m, d):
    return all(stage4[m][d][ins]["status"] == "valid" for ins in INSTRUCTIONS)


def stage4_done(stage4):
    """Cells with a final record; a repeated cell counts once, when its repeat is valid."""
    n = 0
    for m in stage4:
        for d in stage4[m]:
            for e in stage4[m][d].values():
                if "repeat" in e:
                    n += e["status"] == "valid"
                else:
                    n += e["status"] != "pending"
    return n


def fresh_seconds(n_root, cid):
    """{prop: seconds|None} from a BC / M1 cell's own record, stage-4/cells/<cid>/fresh.json `/credit/<prop>`.

    The check record stores these values rounded to 0.1 s; a shown whole second is the original rounded once."""
    path = os.path.join(n_root, "stage-4/cells/%s/fresh.json" % cid)
    rec = load_json(path)
    cr = rec.get("credit")
    if not isinstance(cr, dict):
        raise RecordError("%s: no credit object" % path)
    out = {}
    for p in PROPS:
        c = cr.get(p)
        if not isinstance(c, dict) or "credited" not in c:
            raise RecordError("%s: credit.%s malformed" % (path, p))
        if c["credited"] is True:
            v = c.get("offset_seconds")
            if isinstance(v, bool) or not isinstance(v, (int, float)):
                raise RecordError("%s: credit.%s.offset_seconds not a number" % (path, p))
            out[p] = None if v > CLOCK_LIMIT else float(v)
        else:
            out[p] = None
    return out


B0_TARGET = "<embedded>::testbench.checker_inst.o_%s_wdata_match"


def b0_seconds(n_root, ins, d):
    """{prop: seconds|None} from a B0 run's own record, stage-4/b0-1800-d<d>/serv_insn_<ins>/b0.json (copied from the
    server), `classification.targets.<target>`: `determined_seconds_from_anchor` when `label` is proven and the value
    is inside 1,800 s, else None. The check record stores these values rounded to 0.1 s."""
    path = os.path.join(n_root, "stage-4/b0-1800-d%d/serv_insn_%s/b0.json" % (d, ins))
    rec = load_json(path)
    tg = (rec.get("classification") or {}).get("targets")
    if not isinstance(tg, dict):
        raise RecordError("%s: no classification.targets" % path)
    out = {}
    for p in PROPS:
        t = tg.get(B0_TARGET % p)
        if not isinstance(t, dict):
            raise RecordError("%s: no target for %s" % (path, p))
        v = t.get("determined_seconds_from_anchor")
        ok = t.get("label") in ("proven", "proved") and isinstance(v, (int, float)) and not isinstance(v, bool)
        out[p] = float(v) if ok and v <= CLOCK_LIMIT else None
    return out


def stage4_shown(n_root, stage4):
    """Seconds shown for stage-4 cells: {(method, draw, ins, prop): seconds|None}.

    BC / M1: the cell's fresh.json; B0: the run's b0.json. Each is checked against the 0.1 s check record (same
    proved / not proved, within 0.05 s). The stage4 entries themselves are not changed."""
    shown = {}
    for m in STAGE4_METHODS:
        for d in STAGE4_DRAWS:
            for ins in INSTRUCTIONS:
                e = stage4[m][d][ins]
                for p in PROPS:
                    shown[(m, d, ins, p)] = e[p]
                if e["status"] != "valid":
                    continue
                dd = e["repeat"]["draw"] if "repeat" in e else d
                cid = "a8-%s-%s-%d" % (STAGE4_KINDS[m], ins, dd)
                fr = b0_seconds(n_root, ins, dd) if m == "B0" else fresh_seconds(n_root, cid)
                for p in PROPS:
                    a, b = fr[p], e[p]
                    if (a is None) != (b is None) or (a is not None and abs(a - b) > 0.05 + 1e-9):
                        raise RecordError("%s %s: own record %r and check record %r disagree" % (cid, p, a, b))
                    shown[(m, d, ins, p)] = a
    return shown


# ----------------------------------------------------------------- RQ1

def collect_rq1(n_root, cf=None):
    cf = cf or {}
    data = {"BH": {}, "M3": {}}
    forks, queues = [], []
    for d in RQ1_DRAWS:
        ppath = os.path.join(n_root, "stage-2/pools/d%d-p2list.json" % d)
        p2 = load_json(ppath)
        if p2.get("draw") not in (None, d, str(d)):
            raise RecordError("%s: draw field %r != %d" % (ppath, p2.get("draw"), d))
        data["BH"][d] = {ins: bh_times(p2, ins, ppath) for ins in INSTRUCTIONS}
        for (arm, dd, ins, p), c in cf.items():
            if arm == "bh" and dd == d:
                data["BH"][d][ins][p] = c["stamp"]  # report rule for conditional finals
        data["M3"][d] = {}
        for ins in INSTRUCTIONS:
            apath = os.path.join(n_root, "stage-1/m2c/cells/a8-m2c-%s-%d/audit.json" % (ins, d))
            data["M3"][d][ins] = m3_times(load_json(apath), apath)
            cls = fork_classification(n_root, ins, d)
            if cls == "paired_conditional":
                forks.append("%s-%d" % (ins, d))
            elif cls != "identical_downstream":
                raise RecordError("unknown pair.classification %r for %s-%d" % (cls, ins, d))
            for q in queue_notes(n_root, ins, d):
                q["unit"] = "%s-%d" % (ins, d)
                queues.append(q)
    return data, forks, queues


def count_proved(per_draw):
    n = sum(1 for ins in INSTRUCTIONS for p in PROPS if per_draw[ins][p] is not None)
    both = sum(1 for ins in INSTRUCTIONS if all(per_draw[ins][p] is not None for p in PROPS))
    return n, both


def render_rq1(data, forks, queues, stage4, shown=None, cf=None):
    cols = ["B0", "BC", "M1", "BH", "M3"]
    lines = ["**Table 1 (all-8 rerun). Main result** (seconds on the case clock; BH and M3: draws 22 / 23 / 24; "
             "B0, BC and M1: draws 41 / 42 / 43; \"%s\" = not proved; M3 in clock time; M2 = BH column)." % DASH, "",
             "| Case | Prop. | " + " | ".join(cols) + " |", "|---|---|" + "---|" * len(cols)]

    def s4(method, d, ins, p):
        e = stage4[method][d][ins]
        if e["status"] == "pending":
            return "pending"
        if e["status"] == "invalid":
            return "invalid"
        v = e[p] if shown is None else shown[(method, d, ins, p)]
        return fmt_sec(v) + (" \u2021" if "repeat" in e else "")

    def cell(method, ins, p):
        if method in ("BH", "M3"):
            return triple([fmt_sec(data[method][d][ins][p]) for d in RQ1_DRAWS])
        return triple([s4(method, d, ins, p) for d in STAGE4_DRAWS])

    for ins in INSTRUCTIONS:
        for p in PROPS:
            lines.append("| %s | %s | %s |" % (ins.upper(), p.upper(), " | ".join(cell(m, ins, p) for m in cols)))

    def summary_cell(method, idx):
        if method in ("BH", "M3"):
            return triple([str(count_proved(data[method][d])[idx]) for d in RQ1_DRAWS])
        vals = []
        for d in STAGE4_DRAWS:
            if stage4_draw_complete(stage4, method, d):
                vals.append(str(count_proved(stage4[method][d])[idx]))
            else:
                k = sum(stage4[method][d][ins]["status"] == "valid" for ins in INSTRUCTIONS)
                vals.append("pending (%d of 9 cells)" % k)
        return triple(vals)

    lines.append("| **Proved (of 18)** | | " + " | ".join(summary_cell(m, 0) for m in cols) + " |")
    lines.append("| **Both props (of 9)** | | " + " | ".join(summary_cell(m, 1) for m in cols) + " |")
    lines += ["", "Notes.", "",
              "- Sources (relative to `all8-rerun-2026-12-07/`): BH from `stage-2/pools/d<d>-p2list.json` "
              "(`bh_alone`); M3 from `stage-1/m2c/cells/a8-m2c-<ins>-<d>/audit.json` "
              "(`recomputed.credit.<prop>.offset_seconds`); fork route from `pair.classification` in "
              "`stage-1/tools-global/roots/<ins>-<d>/client/cells/a8-g-<ins>-<d>/cell.json`; B0, BC and M1 from "
              "`stage-4/checks/a8-<b0|bc|m1r>-<ins>-<d>.json` (`credit_seconds`, `valid`)%s." % (
                  "" if shown is None else "; the seconds shown for BC and M1 are the cell's own record "
                  "`stage-4/cells/a8-<bc|m1r>-<ins>-<d>/fresh.json` (`credit.<prop>.offset_seconds`), and for B0 the "
                  "run's own record `stage-4/b0-1800-d<d>/serv_insn_<ins>/b0.json` "
                  "(`classification.targets.<target>.determined_seconds_from_anchor`), each rounded once to a whole "
                  "second (the check record stores them already rounded to 0.1 s)"),
              "- B0, BC and M1 are draws 41–43; BH and M3 are draws 22–24. The draw ids differ: the methods "
              "are independent runs, and draw 41 of B0 has nothing in common with draw 22 of BH.",
              "- \"%s\" = not proved: an explicit null / uncredited value in the record, or a stamp above 1,800 s. "
              "Draw 21 is void and not shown." % DASH,
              "- `pending` = the cell has no check record yet (%d of 81 stage-4 cells have one); a count is given only "
              "when all nine cells of that method and draw have a valid record." % stage4_done(stage4)]
    lines += cfinal_note(cf or {}, RQ1_DRAWS, ("bh",))
    reps = [(m, d, ins, stage4[m][d][ins]) for m in STAGE4_METHODS for d in STAGE4_DRAWS for ins in INSTRUCTIONS
            if "repeat" in stage4[m][d][ins]]
    for m, d, ins, e in reps:
        r = e["repeat"]
        state = {"valid": "", "pending": " The repeat has no check record yet (shown as `pending`).",
                 "invalid": " The repeat is invalid too (shown as `invalid`)."}[e["status"]]
        lines.append("- %s%s %s, draw %d: technical repeat (draw %d, `%s`) of %s, which was invalid: %s.%s" % (
            "\u2021 " if e["status"] == "valid" else "", m, ins.upper(), d, r["draw"], r["cell"], r["of"],
            r["first_problem"], state))
    notes = [("a8-%s-%s-%d" % (STAGE4_KINDS[m], ins, d), stage4[m][d][ins]["reading_note"])
             for m in STAGE4_METHODS for d in STAGE4_DRAWS for ins in INSTRUCTIONS
             if "reading_note" in stage4[m][d][ins]]
    if notes:
        lines.append("- Check records whose `valid_reading` is a text, not a boolean: " + "; ".join(
            "%s: \"%s\"" % n for n in notes) + ".")
    inv = [(m, d, ins, stage4[m][d][ins]["problems"]) for m in STAGE4_METHODS for d in STAGE4_DRAWS
           for ins in INSTRUCTIONS if stage4[m][d][ins]["status"] == "invalid"]
    if inv:
        lines.append("- `invalid` cells (check record not valid): " + "; ".join(
            "a8-%s-%s-%d: %s" % (STAGE4_KINDS[m], ins, d, ", ".join(str(x) for x in pr) or "no problem listed")
            for m, d, ins, pr in inv) + ".")
    if queues:
        qs = "; ".join("%s: %s waited %s s in the queue (`%s`)" % (q["unit"], q["label"], fmt_sec(q["queue_seconds"]),
                                                                    q["file"]) for q in queues)
        lines.append("- Native calls that waited more than 30 s in the shared queue: " + qs + ".")
    else:
        lines.append("- No native call waited more than 30 s in the shared queue.")
    lines.append("- Fork route (`paired_conditional`; BH and M3 downstream differ): "
                 + (", ".join(forks) if forks else "none") + ". All other units: `identical_downstream`.")
    return "\n".join(lines) + "\n"


# ----------------------------------------------------------------- RQ4

ROW_RE = re.compile(r"^\|\s*([A-Z]+)\s*\|\s*(RD|PC)\s*\|(.*)\|\s*$")
SUM_RE = re.compile(r"^\|\s*\*\*(Proved \(of 18\)|Total time of the nine instructions \(s\))\*\*\s*\|\s*\|(.*)\|\s*$")


def parse_cell_value(s):
    """'1,258' -> (1258, False); '**520**' -> (520, True); '—' -> (None, False)."""
    s = s.strip()
    bold = s.startswith("**") and s.endswith("**") and len(s) > 4
    if bold:
        s = s[2:-2].strip()
    if s == DASH:
        return None, bold
    if not re.match(r"^\d{1,3}(,\d{3})*$|^\d+$", s):
        raise RecordError("unparseable table cell %r" % s)
    return int(s.replace(",", "")), bold


def parse_rq4_table(text, source="<text>"):
    header = None
    rows, summary = {}, {}
    for line in text.splitlines():
        line = line.rstrip()
        if line.startswith("| Case | Prop."):
            header = [c.strip() for c in line.strip("|").split("|")][2:]
            continue
        m = SUM_RE.match(line)
        if m:
            vals = [c.strip() for c in m.group(2).split("|")]
            summary[m.group(1)] = [int(v.replace(",", "")) for v in vals]
            continue
        m = ROW_RE.match(line)
        if m:
            vals = [parse_cell_value(c) for c in m.group(3).split("|")]
            rows[(m.group(1).lower(), m.group(2).lower())] = vals
    if header is None:
        raise RecordError("%s: no table header" % source)
    for k, v in list(rows.items()) + [(k, v) for k, v in summary.items()]:
        if len(v) != len(header):
            raise RecordError("%s: row %r has %d cells, header has %d" % (source, k, len(v), len(header)))
    for ins in INSTRUCTIONS:
        for p in PROPS:
            if (ins, p) not in rows:
                raise RecordError("%s: missing row %s %s" % (source, ins.upper(), p.upper()))
    for k in ("Proved (of 18)", "Total time of the nine instructions (s)"):
        if k not in summary:
            raise RecordError("%s: missing summary row %r" % (source, k))
    return {"header": header, "rows": rows, "summary": summary}


def stored_check(parsed, path):
    """The stored summary rows agree with the stored cells (before any report rule is applied)."""
    for j, (n, tot) in enumerate(recompute_rq4(parsed)):
        if n != parsed["summary"][PROVED_KEY_][j] or abs(tot - parsed["summary"][TOTAL_KEY_][j]) > 9:
            raise RecordError("%s: column %d summary %d / %d, recomputed %d / %d" % (
                path, j, parsed["summary"][PROVED_KEY_][j], parsed["summary"][TOTAL_KEY_][j], n, tot))


def recompute_rq4(parsed):
    """Proved count and total per column, from the rounded cells.

    Total = sum over the nine instructions of the instruction's time (the later of RD and PC; 1,800 s when
    either property is open)."""
    out = []
    for j in range(len(parsed["header"])):
        n, tot = 0, 0
        for ins in INSTRUCTIONS:
            vals = [parsed["rows"][(ins, p)][j][0] for p in PROPS]
            n += sum(v is not None for v in vals)
            tot += int(CLOCK_LIMIT) if any(v is None for v in vals) else max(vals)
        out.append((n, tot))
    return out


def collect_rq4(n_root, cf=None):
    cf = cf or {}
    tables = {}
    for d in RQ4_DRAWS:
        path = os.path.join(n_root, "stage-2/checks/d%d-table.md" % d)
        if not os.path.isfile(path):
            raise RecordError("missing record: %s" % path)
        with open(path) as f:
            tables[d] = parse_rq4_table(f.read(), path)
        stored_check(tables[d], path)
        apply_cfinal_rq4(tables[d], d, cf)
    headers = {tuple(t["header"]) for t in tables.values()}
    if len(headers) != 1:
        raise RecordError("RQ4 draw tables have different column headers: %r" % headers)
    return tables


def render_rq4(tables, cf=None):
    header = tables[RQ4_DRAWS[0]]["header"]
    lines = ["**Table 10 (all-8 rerun). BH alone against BH-S and BH-S+** (seconds on the case clock, draws "
             "22 / 23 / 24; \"%s\" = not proved; **bold** = proved only with the pool)." % DASH, "",
             "| Case | Prop. | " + " | ".join(header) + " |", "|---|---|" + "---|" * len(header)]

    def v(cellv):
        s = fmt_sec(cellv[0])
        return "**%s**" % s if cellv[1] else s

    for ins in INSTRUCTIONS:
        for p in PROPS:
            cells = [triple([v(tables[d]["rows"][(ins, p)][j]) for d in RQ4_DRAWS]) for j in range(len(header))]
            lines.append("| %s | %s | %s |" % (ins.upper(), p.upper(), " | ".join(cells)))
    for key in ("Proved (of 18)", "Total time of the nine instructions (s)"):
        cells = [triple([fmt_sec(tables[d]["summary"][key][j]) for d in RQ4_DRAWS]) for j in range(len(header))]
        lines.append("| **%s** | | %s |" % (key, " | ".join(cells)))
    lines += ["", "Notes.", "",
              "- Source: `all8-rerun-2026-12-07/stage-2/checks/d22-table.md`, `d23-table.md`, `d24-table.md` "
              "(per-draw tables, merged here without change except by the conditional-final rule below; their per-cell "
              "end reasons are listed there).",
              "- \"%s\" = not proved by second 1,800. Total time of the nine instructions: per instruction the later "
              "of RD and PC, 1,800 s when either is open (recomputed from the cells and checked)." % DASH,
              "- BH-S at T = 450 and T = 600: shared pool, no LLM. BH-S+: schedule C, T = 600."]
    lines += cfinal_rq4_notes(tables, cf, RQ4_DRAWS)
    return "\n".join(lines) + "\n"


# ----------------------------------------------------------------- RQ4 over six draws (22-27)

RQ4_SIX_DRAWS = [22, 23, 24, 25, 26, 27]
RQ4_GROUPS = [("h1", [22, 23, 24]), ("h2", [25, 26, 27]), ("all6", [22, 23, 24, 25, 26, 27])]
ORDINALS = {1: "first", 2: "second", 3: "third", 4: "fourth", 5: "fifth"}
PROVED_KEY = "Proved (of 18)"
TOTAL_KEY = "Total time of the nine instructions (s)"


def _pool_len(pools_obj, key, path):
    v = pools_obj.get(key)
    if not isinstance(v, dict) or not isinstance(v.get("pool"), list):
        raise RecordError("%s: no %s.pool list" % (path, key))
    return len(v["pool"])


def replaced_unit_note(n_root, sub, path):
    """Facts about the replaced unit of a registered technical repeat, read from its own stage-1 records."""
    unit = sub.get("replaces")
    if not isinstance(unit, str) or not re.match(r"^[a-z]+-\d+$", unit):
        raise RecordError("%s: substitution without a valid 'replaces': %r" % (path, sub))
    cdir = os.path.join(n_root, "stage-1/tools-global/roots/%s/client/cells/a8-g-%s" % (unit, unit))
    cell = load_json(os.path.join(cdir, "cell.json"))
    acc = load_json(os.path.join(cdir, "acceptance.json"))
    wall = cell.get("wall") or {}
    stop_t = wall.get("real_seconds_since_t0")
    if not isinstance(stop_t, (int, float)):
        raise RecordError("%s/cell.json: no wall.real_seconds_since_t0" % cdir)
    stop = cell.get("stop")
    if not isinstance(stop, dict) or not stop.get("outcome"):
        raise RecordError("%s/cell.json: no stop.outcome (was the unit stopped by the controller?)" % cdir)
    targets = ((acc.get("reading") or {}).get("targets")) or {}
    props = {}
    for p in PROPS:
        t = targets.get(p)
        if not isinstance(t, dict) or "credited" not in t:
            raise RecordError("%s/acceptance.json: no reading.targets.%s.credited" % (cdir, p))
        if t["credited"]:
            if not isinstance(t.get("first_defensible_t"), (int, float)):
                raise RecordError("%s/acceptance.json: %s credited without first_defensible_t" % (cdir, p))
            props[p] = float(t["first_defensible_t"])
        else:
            props[p] = None
    rounds = len([f for f in os.listdir(cdir) if re.match(r"^h\d*-request\.json$", f)])
    return {"unit": unit, "stop_t": float(stop_t), "stop_outcome": stop["outcome"], "props": props,
            "helper_rounds": rounds, "records": os.path.relpath(cdir, n_root)}


def substitution_sentence(sub, note):
    proved = ["%s proved (%.1f s)" % (p.upper(), note["props"][p]) for p in PROPS if note["props"][p] is not None]
    open_ = [p.upper() for p in PROPS if note["props"][p] is None]
    parts = " and ".join(proved + (["%s not proved" % " and ".join(open_)] if open_ else []))
    if note["helper_rounds"]:
        parts += " after the %s helper round" % ORDINALS.get(note["helper_rounds"], "%dth" % note["helper_rounds"])
    return ("%s in draw %d is the registered repeat %s; the first unit (%s) was stopped by the controller at "
            "%.1f s with %s." % (sub["case"].upper(), sub["draw"], sub["used_root"], note["unit"],
                                 note["stop_t"], parts))


def collect_rq4_six(n_root, header_ref, cf=None):
    """Per draw: finish table (None = pending) and gather metadata (always required). `cf`: conditional-final
    corrections (cfinal_corrections), applied to each finished table."""
    cf = cf or {}
    out = {}
    for d in RQ4_SIX_DRAWS:
        pdir = os.path.join(n_root, "stage-2/pools")
        p600p, p450p = os.path.join(pdir, "d%d-p2list.json" % d), os.path.join(pdir, "d%d-p2list-T450.json" % d)
        hp = os.path.join(pdir, "d%d-helpers.json" % d)
        p600, p450, helpers = load_json(p600p), load_json(p450p), load_json(hp)
        for obj, path in ((p600, p600p), (p450, p450p)):
            if obj.get("draw") != d or not isinstance(obj.get("pool_size"), int):
                raise RecordError("%s: draw / pool_size malformed" % path)
        n600 = _pool_len(load_json(os.path.join(pdir, "d%d-pools.json" % d)), "d%d-T600" % d, "d%d-pools.json" % d)
        n450 = _pool_len(load_json(os.path.join(pdir, "d%d-pools-T450.json" % d)), "d%d-T450" % d,
                         "d%d-pools-T450.json" % d)
        subs = p600.get("substitutions") or []
        for other, path in ((p450.get("substitutions") or [], p450p), (helpers.get("substitutions") or [], hp)):
            if json.dumps(other, sort_keys=True) != json.dumps(subs, sort_keys=True):
                raise RecordError("%s: substitutions differ from d%d-p2list.json" % (path, d))
        notes = []
        for s in subs:
            if s.get("draw") != d or s.get("case") not in INSTRUCTIONS or not s.get("used_root") \
                    or s.get("technically_valid") is not True:
                raise RecordError("%s: malformed substitution %r" % (p600p, s))
            reg = record_path(n_root, s.get("registration"))
            if not reg or not os.path.isfile(reg):
                raise RecordError("%s: substitution registration file missing: %r" % (p600p, reg))
            notes.append((s, replaced_unit_note(n_root, s, p600p)))
        commits = None
        if "stage1_commits" in helpers:
            sc = helpers["stage1_commits"]
            if not isinstance(sc, dict) or any(not isinstance(v, dict) or not v.get("all8.commit") for v in sc.values()):
                raise RecordError("%s: stage1_commits malformed" % hp)
            commits = {ins: sc[ins]["all8.commit"] for ins in sc}
        tpath = os.path.join(n_root, "stage-2/checks/d%d-table.md" % d)
        table, lanes = None, None
        if os.path.isfile(tpath):
            with open(tpath) as f:
                table = parse_rq4_table(f.read(), tpath)
            stored_check(table, tpath)
            apply_cfinal_rq4(table, d, cf)
            if table["header"] != header_ref:
                raise RecordError("%s: header %r differs from draws 22-24" % (tpath, table["header"]))
            if not isinstance(p600.get("list"), list):
                raise RecordError("%s: no list of BH-S+ cells" % p600p)
            lanes = 0
            for ins in p600["list"]:
                cp = os.path.join(n_root, "stage-2/p2/cells/s2c-d%d-%s/cell.json" % (d, ins))
                c = load_json(cp)
                if not isinstance(c.get("l"), dict) or not isinstance(c["l"].get("started"), bool):
                    raise RecordError("%s: no boolean l.started" % cp)
                lanes += c["l"]["started"]
        out[d] = {"table": table, "pool_t600": p600["pool_size"], "pool_t450": p450["pool_size"],
                  "pool_t600_listed": n600, "pool_t450_listed": n450, "substitutions": notes,
                  "commits": commits, "lanes": lanes,
                  "bh_p2": {ins: bh_times(p600, ins, p600p) for ins in INSTRUCTIONS}}
        for (arm, dd, ins, p), c in cf.items():
            if arm == "bh" and dd == d:
                out[d]["bh_p2"][ins][p] = c["stamp"]  # report rule for conditional finals
    return out


def _col(six, d, j):
    """{(ins, p): seconds|None} for column j of draw d (draw must be finished)."""
    return {k: v[j][0] for k, v in six[d]["table"]["rows"].items()}


def gains_losses(cond, base):
    gains = [(ins, p) for ins in INSTRUCTIONS for p in PROPS if cond[(ins, p)] is not None and base[(ins, p)] is None]
    losses = [(ins, p) for ins in INSTRUCTIONS for p in PROPS if cond[(ins, p)] is None and base[(ins, p)] is not None]
    return gains, losses


def _names(lst):
    return ", ".join("%s %s" % (i.upper(), p.upper()) for i, p in lst) or "none"


def upper_median(values):
    """Upper median; None (not proved) sorts above every time. Returns None when that median is unproved."""
    if not values:
        return None
    s = sorted(values, key=lambda v: float("inf") if v is None else v)
    return s[len(s) // 2]


def render_rq4_six(six, header, cf=None):
    done = [d for d in RQ4_SIX_DRAWS if six[d]["table"] is not None]
    pend = [d for d in RQ4_SIX_DRAWS if six[d]["table"] is None]
    subs = {(s["case"], d) for d in RQ4_SIX_DRAWS for s, _ in six[d]["substitutions"]}
    sub_cases = {c for c, _ in subs}
    lines = ["**Table 10 (all-8 rerun, six draws). BH alone against BH-S and BH-S+** (draws 22–27; each cell: "
             "proved in k of n finished draws · upper median time in seconds on the case clock, an open property "
             "counting as later than 1,800 s; \"%s\" = the median draw does not prove it; per-draw times in "
             "`rq4-per-draw.md`)." % DASH, "",
             "| Case | Prop. | " + " | ".join(header) + " |", "|---|---|" + "---|" * len(header)]
    for ins in INSTRUCTIONS:
        for p in PROPS:
            cells = []
            for j in range(len(header)):
                if not done:
                    cells.append("pending")
                    continue
                vals = [six[d]["table"]["rows"][(ins, p)][j][0] for d in done]
                k = sum(v is not None for v in vals)
                cells.append("%d/%d · %s" % (k, len(done), fmt_sec(upper_median(vals))))
            lines.append("| %s%s | %s | %s |" % (ins.upper(), " ‡" if ins in sub_cases else "", p.upper(),
                                                " | ".join(cells)))
    for key, label in ((PROVED_KEY, "Proved (of 18), draws 22 / 23 / 24 / 25 / 26 / 27"),
                       (TOTAL_KEY, "Total time of the nine instructions (s), draws 22–27")):
        cells = []
        for j in range(len(header)):
            cells.append(" / ".join(fmt_sec(six[d]["table"]["summary"][key][j]) if six[d]["table"] else "pending"
                                    for d in RQ4_SIX_DRAWS))
        lines.append("| **%s** | | %s |" % (label, " | ".join(cells)))
    lines += ["", "Notes.", "",
              "- Source: `all8-rerun-2026-12-07/stage-2/checks/d<d>-table.md` (per-draw finish tables) and "
              "`stage-2/pools/d<d>-p2list.json`, `d<d>-p2list-T450.json`, `d<d>-helpers.json`.",
              "- Finished draws: %s. Pending (no finish table yet): %s." % (
                  ", ".join(map(str, done)) or "none", ", ".join(map(str, pend)) or "none"),
              "- Draws 25–27 are BH-only draws for RQ4 (no M3); Table 1 uses draws 22–24.",
              "- Upper median: of n values, the (n // 2 + 1)-th smallest (for six draws, the fourth)."]
    lines += cfinal_rq4_notes({d: six[d]["table"] for d in RQ4_SIX_DRAWS if six[d]["table"]}, cf, RQ4_SIX_DRAWS)
    lines += _sub_notes(six)
    return "\n".join(lines) + "\n"


def _sub_notes(six):
    out = []
    for d in RQ4_SIX_DRAWS:
        for s, note in six[d]["substitutions"]:
            out.append("- ‡ " + substitution_sentence(s, note) + " (registration `%s`; the replaced unit's "
                       "records `%s` are read only for this note.)" % (
                           os.path.basename(s["registration"]), note["records"]))
    return out


def render_rq4_per_draw(six, header, cf=None):
    subs = {(s["case"], d) for d in RQ4_SIX_DRAWS for s, _ in six[d]["substitutions"]}
    lines = ["**Table 10b (all-8 rerun). RQ4 per draw** (seconds on the case clock; \"%s\" = not proved; **bold** = "
             "proved only with the pool; ‡ = registered technical repeat; `pending` = finish table not written "
             "yet)." % DASH]
    for j, col in enumerate(header):
        lines += ["", "*%s*" % col, "",
                  "| Case | Prop. | " + " | ".join("d%d" % d for d in RQ4_SIX_DRAWS) + " |",
                  "|---|---|" + "---|" * len(RQ4_SIX_DRAWS)]
        for ins in INSTRUCTIONS:
            for p in PROPS:
                cells = []
                for d in RQ4_SIX_DRAWS:
                    t = six[d]["table"]
                    if t is None:
                        cells.append("pending")
                        continue
                    v, bold = t["rows"][(ins, p)][j]
                    s = fmt_sec(v)
                    s = "**%s**" % s if bold else s
                    cells.append(s + (" ‡" if (ins, d) in subs else ""))
                lines.append("| %s | %s | %s |" % (ins.upper(), p.upper(), " | ".join(cells)))
        for key in (PROVED_KEY, TOTAL_KEY):
            cells = [fmt_sec(six[d]["table"]["summary"][key][j]) if six[d]["table"] else "pending"
                     for d in RQ4_SIX_DRAWS]
            lines.append("| **%s** | | %s |" % (key, " | ".join(cells)))
    lines += ["", "Notes.", "",
              "- Source: `all8-rerun-2026-12-07/stage-2/checks/d<d>-table.md`, merged without change except by the "
              "conditional-final rule below.",
              "- Pool sizes (helpers, T = 450 / T = 600): " + "; ".join(
                  "d%d %d / %d" % (d, six[d]["pool_t450"], six[d]["pool_t600"]) for d in RQ4_SIX_DRAWS) + "."]
    lines += cfinal_rq4_notes({d: six[d]["table"] for d in RQ4_SIX_DRAWS if six[d]["table"]}, cf, RQ4_SIX_DRAWS)
    lines += _sub_notes(six)
    return "\n".join(lines) + "\n"


def build_rq4_six_keys(six, header):
    """Keys for six RQ4 draws (22-27). Existing three-draw keys are not touched.

      rq4_<c>_proved_d<d>, rq4_<c>_total_d<d>, rq4_<c>_pct_d<d>   d = 25, 26, 27 (`pending` until finished)
      rq4_<c>_proved_<g>        proved summed over the group (of 54 for h1/h2, of 108 for all6); g = h1 (22-24),
                                h2 (25-27), all6 (22-27); `pending` until every draw of the group is finished
      rq4_<c>_total_<g>         total time summed over the group; rq4_<c>_pct_<g> percent against BH alone (c != bh)
      rq4_<c>_gains_d<d>, rq4_<c>_ngains_d<d>     properties c proves and BH alone does not (named / count)
      rq4_<c>_losses_d<d>, rq4_<c>_nlosses_d<d>   properties BH alone proves and c does not; c in bhs450, bhs600,
                                bhsplus; d = 22..27; rq4_<c>_ngains_<g>, rq4_<c>_nlosses_<g> summed per group
      rq4_pool_t450_d<d>, rq4_pool_t600_d<d>      pool sizes (helpers) for d = 22..27
      rq4_bhsplus_lanes_d<d>    BH-S+ learning lanes started in the draw (l.started), d = 22..27
      rq4_reading_a_<g>         finished draws of the group in which BH-S+ proves more than BH alone
      rq4_reading_b_<g>         finished draws of the group in which BH-S T = 600 gains >= 2 properties over BH
      rq4_reading_<a|b>_<g>_done  number of finished draws counted
      rq4_draws_finished        finished RQ4 draws among 22-27
      rq4_stage1_commits_d<d>   short commit: instructions (from d<d>-helpers.json; `not recorded` for 22-24)
      rq4_stage1_commit_<short>_units   units that ran on that core commit, draws 25-27
      rq4_substitution_d<d>     "slt-25 -> slt-28" (or `none`); rq4_subst_<unit>_stop_s, _rd_s, _pc_s,
                                _helper_rounds: facts of the replaced unit (`not proved` when open)
    """
    k = {}
    ckeys = [RQ4_COND_KEYS[c] for c in header]
    bh_j = header.index("BH alone")
    fin = {d: six[d]["table"] is not None for d in RQ4_SIX_DRAWS}
    k["rq4_draws_finished"] = str(sum(fin.values()))
    for d in RQ4_SIX_DRAWS:
        k["rq4_pool_t450_d%d" % d] = str(six[d]["pool_t450"])
        k["rq4_pool_t600_d%d" % d] = str(six[d]["pool_t600"])
        k["rq4_bhsplus_lanes_d%d" % d] = str(six[d]["lanes"]) if fin[d] else "pending"
        com = six[d]["commits"]
        if com is None:
            k["rq4_stage1_commits_d%d" % d] = "not recorded"
        else:
            by = {}
            for ins in INSTRUCTIONS:
                if ins not in com:
                    raise RecordError("draw %d: stage1_commits has no %s" % (d, ins))
                by.setdefault(com[ins][:7], []).append(ins)
            k["rq4_stage1_commits_d%d" % d] = "; ".join("%s: %s" % (c, ", ".join(v)) for c, v in sorted(by.items()))
        subs = six[d]["substitutions"]
        k["rq4_substitution_d%d" % d] = ", ".join("%s -> %s" % (n["unit"], s["used_root"]) for s, n in subs) or "none"
        for s, n in subs:
            base = "rq4_subst_%s" % n["unit"].replace("-", "")
            k[base + "_stop_s"] = "%.1f" % n["stop_t"]
            for p in PROPS:
                k[base + "_%s_s" % p] = "%.1f" % n["props"][p] if n["props"][p] is not None else "not proved"
            k[base + "_helper_rounds"] = str(n["helper_rounds"])
    units = {}
    for d in (25, 26, 27):
        com = six[d]["commits"] or {}
        subs = {s["case"]: s["used_root"] for s, _ in six[d]["substitutions"]}
        for ins in INSTRUCTIONS:
            if ins in com:
                units.setdefault(com[ins][:7], []).append(subs.get(ins, "%s-%d" % (ins, d)))
    for c, v in sorted(units.items()):
        k["rq4_stage1_commit_%s_units" % c] = ", ".join(v)
    for d in (25, 26, 27):
        for j, c in enumerate(ckeys):
            t = six[d]["table"]
            k["rq4_%s_proved_d%d" % (c, d)] = str(t["summary"][PROVED_KEY][j]) if t else "pending"
            k["rq4_%s_total_d%d" % (c, d)] = fmt_sec(t["summary"][TOTAL_KEY][j]) if t else "pending"
            if c != "bh":
                k["rq4_%s_pct_d%d" % (c, d)] = (pct_change(t["summary"][TOTAL_KEY][j], t["summary"][TOTAL_KEY][bh_j])
                                               if t else "pending")
    gl = {}
    for d in RQ4_SIX_DRAWS:
        for j, c in enumerate(ckeys):
            if c == "bh":
                continue
            if fin[d]:
                g, l = gains_losses(_col(six, d, j), _col(six, d, bh_j))
                gl[(c, d)] = (g, l)
                k["rq4_%s_gains_d%d" % (c, d)], k["rq4_%s_ngains_d%d" % (c, d)] = _names(g), str(len(g))
                k["rq4_%s_losses_d%d" % (c, d)], k["rq4_%s_nlosses_d%d" % (c, d)] = _names(l), str(len(l))
            else:
                for x in ("gains", "ngains", "losses", "nlosses"):
                    k["rq4_%s_%s_d%d" % (c, x, d)] = "pending"
    for g, ds in RQ4_GROUPS:
        complete = all(fin[d] for d in ds)
        for j, c in enumerate(ckeys):
            if complete:
                k["rq4_%s_proved_%s" % (c, g)] = str(sum(six[d]["table"]["summary"][PROVED_KEY][j] for d in ds))
                tot = sum(six[d]["table"]["summary"][TOTAL_KEY][j] for d in ds)
                k["rq4_%s_total_%s" % (c, g)] = fmt_sec(tot)
                if c != "bh":
                    k["rq4_%s_pct_%s" % (c, g)] = pct_change(
                        tot, sum(six[d]["table"]["summary"][TOTAL_KEY][bh_j] for d in ds))
                    k["rq4_%s_ngains_%s" % (c, g)] = str(sum(len(gl[(c, d)][0]) for d in ds))
                    k["rq4_%s_nlosses_%s" % (c, g)] = str(sum(len(gl[(c, d)][1]) for d in ds))
            else:
                k["rq4_%s_proved_%s" % (c, g)] = k["rq4_%s_total_%s" % (c, g)] = "pending"
                if c != "bh":
                    k["rq4_%s_pct_%s" % (c, g)] = "pending"
                    k["rq4_%s_ngains_%s" % (c, g)] = k["rq4_%s_nlosses_%s" % (c, g)] = "pending"
        done = [d for d in ds if fin[d]]
        jp, j6 = ckeys.index("bhsplus"), ckeys.index("bhs600")
        k["rq4_reading_a_%s" % g] = str(sum(
            six[d]["table"]["summary"][PROVED_KEY][jp] > six[d]["table"]["summary"][PROVED_KEY][bh_j] for d in done))
        k["rq4_reading_b_%s" % g] = str(sum(len(gl[("bhs600", d)][0]) >= 2 for d in done))
        k["rq4_reading_a_%s_done" % g] = k["rq4_reading_b_%s_done" % g] = str(len(done))
    return k


def rq4_six_checks(six, header):
    """Consistency checks (reported, never 'fixed'): recomputed counts/totals, BH alone vs p2list, pool sizes."""
    issues = []
    bh_j = header.index("BH alone")
    for d in RQ4_SIX_DRAWS:
        if six[d]["pool_t600"] != six[d]["pool_t600_listed"] or six[d]["pool_t450"] != six[d]["pool_t450_listed"]:
            issues.append("d%d: pool_size %d / %d (T450 / T600) but pools files list %d / %d helpers" % (
                d, six[d]["pool_t450"], six[d]["pool_t600"], six[d]["pool_t450_listed"], six[d]["pool_t600_listed"]))
        t = six[d]["table"]
        if t is None:
            continue
        for j, col in enumerate(header):
            n, tot = recompute_rq4(t)[j]
            if n != t["summary"][PROVED_KEY][j] or abs(tot - t["summary"][TOTAL_KEY][j]) > 9:
                issues.append("d%d %s: table %d / %d, recomputed %d / %d" % (
                    d, col, t["summary"][PROVED_KEY][j], t["summary"][TOTAL_KEY][j], n, tot))
        for ins in INSTRUCTIONS:
            for p in PROPS:
                r = six[d]["bh_p2"][ins][p]
                r = None if r is None else int(r + 0.5)
                if t["rows"][(ins, p)][bh_j][0] != r:
                    issues.append("d%d BH alone %s %s: table %s, p2list %s" % (
                        d, ins.upper(), p.upper(), t["rows"][(ins, p)][bh_j][0], r))
    return issues


# ----------------------------------------------------------------- RQ2

RQ2_MAIN_RE = re.compile(
    r"^(?P<unit>[a-z]+-\d+)\s+(?P<req>\d+)/(?P<prod>\d+)\s+(?P<hel>\S+)\s+(?P<ends>\S+)\s+\|"
    r"(?P<bh>.*?)\s(?P<bhw>yes|no)\s+\|(?P<m3>.*?)\s(?P<m3w>yes|no)\s+\|\s*(?P<end>\S+)\s*$")
RQ2_SRC_RE = re.compile(r"M3 helpers imported (\d+) dispatch (\d+) limit (\d+)")
VAL_RE = re.compile(r"n/a \(no BH final launched\)|—|\d+(?:\.\d+)?")


def _vals(s, where):
    toks = VAL_RE.findall(s)
    if len(toks) != 2:
        raise RecordError("%s: expected two RD / PC values, got %r" % (where, s))
    out = []
    for t in toks:
        if t == DASH:
            out.append(None)
        elif t.startswith("n/a"):
            out.append("n/a")
        else:
            out.append(float(t))
    return out


def _pairs(s, where):
    out = []
    for part in s.split(","):
        k, _, v = part.partition(":")
        if not k.isdigit() or not v.replace(".", "", 1).isdigit():
            raise RecordError("%s: bad round list %r" % (where, s))
        out.append((int(k), float(v)))
    return out


def parse_rq2_show(text, source="<text>"):
    units = []
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        if not line.strip() or line.startswith("unit "):
            i += 1
            continue
        m = RQ2_MAIN_RE.match(line)
        if not m:
            raise RecordError("%s: unparseable line %d: %r" % (source, i + 1, line))
        if i + 1 >= len(lines):
            raise RecordError("%s: unit %s has no sources line" % (source, m.group("unit")))
        s = RQ2_SRC_RE.search(lines[i + 1])
        if not lines[i + 1].strip().startswith("sources") or not s:
            raise RecordError("%s: unit %s sources line malformed" % (source, m.group("unit")))
        where = "%s:%s" % (source, m.group("unit"))
        bh = _vals(m.group("bh"), where)
        m3 = _vals(m.group("m3"), where)
        helpers = _pairs(m.group("hel"), where)
        ends = _pairs(m.group("ends"), where)
        units.append({
            "unit": m.group("unit"), "ins": m.group("unit").split("-")[0],
            "requested": int(m.group("req")), "produced": int(m.group("prod")),
            "helpers_per_round": [(k, int(v)) for k, v in helpers],
            "round_ends": ends,
            "bh": {"rd": bh[0], "pc": bh[1]}, "m3": {"rd": m3[0], "pc": m3[1]},
            "bh_whole": m.group("bhw"), "m3_whole": m.group("m3w"),
            "end": m.group("end"),
            "m3_helpers_imported": int(s.group(1)), "dispatch": int(s.group(2)), "limit": int(s.group(3)),
        })
        i += 2
    if not units:
        raise RecordError("%s: no units parsed" % source)
    return units


def classify_vs_cap2(unit_times, cap2_times, rounds_used, end):
    """unit_times: {prop: s|None|'n/a'}; cap2_times: {prop: [s|None, ...]} over the cap-2 draws.

    Returns (label, details). Label is 'n/a (no 3rd round)', 'gained', 'later', 'gained; later' or 'no change'.
    """
    if rounds_used < 3 or end.startswith("stock_fork"):
        return "n/a (no 3rd round)", []
    gained, later = [], []
    for p in PROPS:
        u = unit_times.get(p)
        if not isinstance(u, (int, float)):
            continue
        proved2 = [t for t in cap2_times[p] if t is not None]
        if not proved2:
            gained.append(p)
        elif u > max(proved2) + LATER_MARGIN:
            later.append(p)
    labels = []
    if gained:
        labels.append("gained (%s)" % ", ".join(p.upper() for p in gained))
    if later:
        labels.append("later (%s)" % ", ".join(p.upper() for p in later))
    return ("; ".join(labels) if labels else "no change"), {"gained": gained, "later": later}


def find_one(n_root, pattern, what):
    hits = sorted(glob.glob(os.path.join(n_root, pattern)))
    if len(hits) != 1:
        raise RecordError("%s: expected exactly one record matching %s, found %d" % (what, pattern, len(hits)))
    return hits[0]


def arm_credit(pair, arm, path):
    arms = pair.get("arms")
    if not isinstance(arms, dict) or not isinstance(arms.get(arm), dict) \
            or not isinstance(arms[arm].get("credited"), dict):
        raise RecordError("%s: no pair.arms.%s.credited" % (path, arm))
    out = {}
    for p in PROPS:
        e = arms[arm]["credited"].get(p)
        if e is None:
            out[p] = None
        elif isinstance(e, dict) and isinstance(e.get("t"), (int, float)):
            out[p] = float(e["t"]) if e["t"] <= CLOCK_LIMIT else None
        else:
            raise RecordError("%s: pair.arms.%s.credited.%s malformed: %r" % (path, arm, p, e))
    return out, {p: (arms[arm]["credited"].get(p) or {}).get("stage") for p in PROPS}


def same_time(listed, record):
    """Listing value (float/None/'n/a') against a record value (float/None), at the listing's precision."""
    if listed is None or record is None or listed == "n/a":
        return listed is None and record is None
    tol = 0.5 if float(listed).is_integer() else 0.05
    return abs(float(listed) - record) <= tol + 1e-9


def collect_rq2(n_root, rq1):
    path = os.path.join(n_root, "stage-3/checks/rq2-show-20261208.txt")
    if not os.path.isfile(path):
        raise RecordError("missing record: %s" % path)
    with open(path) as f:
        units = parse_rq2_show(f.read(), path)
    warnings, xcheck = [], []
    for u in units:
        if u["ins"] not in INSTRUCTIONS:
            raise RecordError("%s: unknown instruction in unit %s" % (path, u["ins"]))
        u["helpers_certified"] = sum(n for _, n in u["helpers_per_round"])
        if u["helpers_certified"] != u["m3_helpers_imported"]:
            warnings.append("%s: helpers per round sum to %d but M3 imported %d"
                            % (u["unit"], u["helpers_certified"], u["m3_helpers_imported"]))
        # global cell record (BH arm, fork data) and M3 audit, both local copies under stage-3/
        unit = u["unit"]
        gpath = find_one(n_root, "stage-3/tools-global/*/roots/%s/client/cells/a8*-g-%s/cell.json" % (unit, unit),
                         unit)
        cell = load_json(gpath)
        pair = cell.get("pair")
        if not isinstance(pair, dict) or not pair.get("classification"):
            raise RecordError("%s: no pair.classification" % gpath)
        bh_rec, bh_stage = arm_credit(pair, "bh", gpath)
        m2_rec, m2_stage = arm_credit(pair, "m2", gpath)
        apath = find_one(n_root, "stage-3/m2c/cells/a8*-m2c-%s/audit.json" % unit, unit)
        m3_rec = m3_times(load_json(apath), apath)
        u["records"] = {"global_cell": os.path.relpath(gpath, n_root), "m3_audit": os.path.relpath(apath, n_root)}
        u["listing_bh"] = dict(u["bh"])
        if u["end"].startswith("stock_fork"):
            if pair["classification"] != "paired_conditional":
                raise RecordError("%s: fork unit %s has classification %r" % (gpath, unit, pair["classification"]))
            if not isinstance(pair.get("fork_t"), (int, float)):
                raise RecordError("%s: fork unit %s has no numeric fork_t" % (gpath, unit))
            u["fork"] = {"fork_t": float(pair["fork_t"]), "naturally_pending": pair.get("naturally_pending") or [],
                         "bh_credited": {p: [bh_rec[p], bh_stage[p]] for p in PROPS},
                         "m2_credited": {p: [m2_rec[p], m2_stage[p]] for p in PROPS}}
            u["bh"] = dict(bh_rec)  # BH from pair.arms.bh.credited, not the listing's "n/a"
        for method, listed, rec, src in (("BH", u["listing_bh"], bh_rec, "pair.arms.bh.credited"),
                                         ("M3", u["m3"], m3_rec, "recomputed.credit")):
            for p in PROPS:
                if listed[p] == "n/a":
                    continue  # fork unit without a BH final in the listing; covered by the fork footnote
                ok = same_time(listed[p], rec[p])
                xcheck.append({"unit": unit, "method": method, "prop": p, "listing": listed[p],
                               "record": rec[p], "record_field": src, "agree": ok,
                               "record_file": u["records"]["global_cell" if method == "BH" else "m3_audit"],
                               "record_stage": (bh_stage[p] if method == "BH" else None)})
        rounds_used = len(u["round_ends"])
        u["rounds_used"] = rounds_used
        u["vs_cap2"] = {}
        for method, key in (("BH", "bh"), ("M3", "m3")):
            cap2 = {p: [rq1[method][d][u["ins"]][p] for d in RQ1_DRAWS] for p in PROPS}
            label, det = classify_vs_cap2(u[key], cap2, rounds_used, u["end"])
            u["vs_cap2"][method] = {"label": label, "detail": det}
    return units, warnings, xcheck


def render_rq2(units, xcheck=()):
    lines = ["**Table 4 (all-8 rerun). More helper rounds in the same budget: BH and M3 at cap 4** (seconds on the "
             "case clock; RD / PC; \"%s\" = not proved)." % DASH, "",
             "| Unit | Rounds (req. / prod.) | Helpers certified (per round) | Round ends (s) | BH RD / PC | "
             "M3 RD / PC | M3 final dispatch (s) | Final limit (s) | End | vs cap 2 (draws 22–24) |",
             "|---|---|---|---|---|---|---|---|---|---|"]

    def rp(t):
        return " / ".join("n/a" if t[p] == "n/a" else fmt_sec(t[p]) for p in PROPS)

    for u in units:
        bh_l, m3_l = u["vs_cap2"]["BH"]["label"], u["vs_cap2"]["M3"]["label"]
        vs = bh_l if bh_l == m3_l else "BH: %s; M3: %s" % (bh_l, m3_l)
        lines.append("| %s | %d / %d | %d (%s) | %s | %s | %s | %s | %s | `%s` | %s |" % (
            u["unit"] + (" †" if "fork" in u else ""), u["requested"], u["produced"], u["helpers_certified"],
            ", ".join(str(n) for _, n in u["helpers_per_round"]),
            ", ".join(fmt_sec(t) for _, t in u["round_ends"]),
            rp(u["bh"]), rp(u["m3"]), fmt_sec(u["dispatch"]), fmt_sec(u["limit"]), u["end"], vs))
    lines += ["", "Notes.", "",
              "- Source: `all8-rerun-2026-12-07/stage-3/checks/rq2-show-20261208.txt` (determination stamps); the "
              "cap-2 comparison uses the Table 1 records of draws 22–24 (`stage-2/pools/d<d>-p2list.json`, "
              "`stage-1/m2c/cells/a8-m2c-<ins>-<d>/audit.json`).",
              "- \"%s\" = not proved by second 1,800." % DASH,
              "- Rounds: requested / produced as in the listing. Helpers certified: sum of the listing's helpers per "
              "round (equals the M3 helpers imported in every unit unless noted below).",
              "- vs cap 2: `gained` = proves a property that none of the three cap-2 draws proves for that method; "
              "`later` = a property proved in both is more than 300 s later than the slowest cap-2 time; otherwise "
              "`no change`; `n/a (no 3rd round)` = fewer than 3 rounds used (including fork units, end `stock_fork`). "
              "Shown once when BH and M3 agree."]
    for u in units:
        if "fork" not in u:
            continue
        fk = u["fork"]

        def cred(c):
            got = ["%s %s s (stage %s)" % (p.upper(), fmt_sec(c[p][0]), c[p][1]) for p in PROPS if c[p][0] is not None]
            return ", ".join(got) if got else "nothing"
        lines.append("- † %s: fork route at %s s; helper still pending at the fork: %s. BH arm credited %s; "
                     "M2 arm credited %s (BH column from `pair.arms.bh.credited` in `%s`; the listing shows "
                     "%s)." % (u["unit"], fmt_sec(fk["fork_t"]),
                               ", ".join("`%s`" % h for h in fk["naturally_pending"]) or "none recorded",
                               cred(fk["bh_credited"]), cred(fk["m2_credited"]), u["records"]["global_cell"],
                               rp(u["listing_bh"])))
    bad = [x for x in xcheck if not x["agree"]]
    if xcheck:
        if bad:
            lines.append("- Cross-check of the listing against the local per-unit records (BH: `pair.arms.bh.credited` "
                         "of the global cell; M3: `recomputed.credit` of the M3 audit); the table keeps the listing "
                         "values. Listing = stamped determination time read from the server; local cell record "
                         "(`pair.arms.bh.credited`, stage final-shared) = a later time of the same call. "
                         "Differences: " + "; ".join(
                             "%s %s %s listing %s, record %s (`%s`%s)" % (
                                 x["unit"], x["method"], x["prop"].upper(),
                                 "n/a" if x["listing"] == "n/a" else fmt_sec(x["listing"]),
                                 DASH if x["record"] is None else "%.1f" % x["record"], x["record_file"],
                                 ", stage %s" % x["record_stage"] if x["record_stage"] else "")
                             for x in bad) + ".")
        else:
            lines.append("- The listing's BH and M3 times agree with the local per-unit records.")
    return "\n".join(lines) + "\n"


# ----------------------------------------------------------------- report keys and assembly

RQ4_COND_KEYS = {"BH alone": "bh", "BH-S T = 450": "bhs450", "BH-S T = 600": "bhs600", "BH-S+ (C, T = 600)": "bhsplus"}


def pct_change(new, base):
    return "{:+d}".format(int(round(100.0 * (new - base) / base)))


def build_report_keys(rq1, rq4, rq2, stage4=None):
    """Flat {{key}} values for REPORT.template.md (all strings).

    Available keys (d = 22, 23, 24):
      bh_proved_d<d>, m3_proved_d<d>     proved of 18 (Table 1)
      bh_both_d<d>, m3_both_d<d>         both properties of 9
      bh_total54, m3_total54             proved of 54 over the three draws
      rq4_<c>_proved_d<d>                RQ4 proved of 18, c in bh, bhs450, bhs600, bhsplus
      rq4_<c>_total_d<d>                 RQ4 total time of the nine instructions (s, with separators)
      rq4_<c>_total_sum                  sum of the three draws' totals
      rq4_<c>_pct_d<d>                   signed whole-percent change of the total against BH alone (c != bh)
      rq4_<c>_pct_pooled                 same, on the sums over the three draws
      rq2_units                          units in the RQ2 listing
      rq2_used_3rd_round                 units that used 3 or more rounds (not fork units)
      rq2_gained, rq2_later, rq2_no_change   RQ2 classification against cap 2 (defined only when BH and M3 agree)
      rq2_bh_<x>, rq2_m3_<x>             same, per method (x = gained, later, no_change)
      <m>_proved_d<d>, <m>_both_d<d>     m in b0, bc, m1; d = 41, 42, 43; `pending` until all 9 cells are valid
      <m>_total54                        proved of 54; `pending` until all three draws are complete
      <m>_<ins>_<prop>_draws             ins in add, xori; prop in rd, pc: draws in which it is proved, among
                                         the finished draws (valid record)
      <m>_<ins>_<prop>_draws_done        number of finished draws counted in the key above
      stage4_cells_done                  stage-4 cells with a check record (of 81)
    """
    k = {}
    for m, key in (("BH", "bh"), ("M3", "m3")):
        tot = 0
        for d in RQ1_DRAWS:
            n, both = count_proved(rq1[m][d])
            k["%s_proved_d%d" % (key, d)] = str(n)
            k["%s_both_d%d" % (key, d)] = str(both)
            tot += n
        k["%s_total54" % key] = str(tot)
    header = rq4[RQ4_DRAWS[0]]["header"]
    totals = {}
    for j, col in enumerate(header):
        if col not in RQ4_COND_KEYS:
            raise RecordError("RQ4 column %r has no report key" % col)
        c = RQ4_COND_KEYS[col]
        totals[c] = {d: rq4[d]["summary"]["Total time of the nine instructions (s)"][j] for d in RQ4_DRAWS}
        for d in RQ4_DRAWS:
            k["rq4_%s_proved_d%d" % (c, d)] = str(rq4[d]["summary"]["Proved (of 18)"][j])
            k["rq4_%s_total_d%d" % (c, d)] = fmt_sec(totals[c][d])
        k["rq4_%s_total_sum" % c] = fmt_sec(sum(totals[c].values()))
    if "bh" not in totals:
        raise RecordError("RQ4 tables have no 'BH alone' column")
    for c in totals:
        if c == "bh":
            continue
        for d in RQ4_DRAWS:
            k["rq4_%s_pct_d%d" % (c, d)] = pct_change(totals[c][d], totals["bh"][d])
        k["rq4_%s_pct_pooled" % c] = pct_change(sum(totals[c].values()), sum(totals["bh"].values()))
    k["rq2_units"] = str(len(rq2))
    k["rq2_used_3rd_round"] = str(sum(1 for u in rq2 if not u["vs_cap2"]["BH"]["label"].startswith("n/a")))
    per = {}
    for m in ("BH", "M3"):
        labs = [u["vs_cap2"][m]["label"] for u in rq2]
        per[m] = {"gained": sum("gained" in l for l in labs), "later": sum("later" in l for l in labs),
                  "no_change": sum(l == "no change" for l in labs)}
        for x, v in per[m].items():
            k["rq2_%s_%s" % (m.lower(), x)] = str(v)
    if per["BH"] == per["M3"]:
        for x, v in per["BH"].items():
            k["rq2_%s" % x] = str(v)
    if stage4 is not None:
        k["stage4_cells_done"] = str(stage4_done(stage4))
        for m in STAGE4_METHODS:
            mk = m.lower()
            tot, complete = 0, True
            for d in STAGE4_DRAWS:
                if stage4_draw_complete(stage4, m, d):
                    n, both = count_proved(stage4[m][d])
                    k["%s_proved_d%d" % (mk, d)], k["%s_both_d%d" % (mk, d)] = str(n), str(both)
                    tot += n
                else:
                    k["%s_proved_d%d" % (mk, d)] = k["%s_both_d%d" % (mk, d)] = "pending"
                    complete = False
            k["%s_total54" % mk] = str(tot) if complete else "pending"
            for ins in ("add", "xori"):
                for p in PROPS:
                    fin = [stage4[m][d][ins] for d in STAGE4_DRAWS if stage4[m][d][ins]["status"] == "valid"]
                    k["%s_%s_%s_draws" % (mk, ins, p)] = str(sum(e[p] is not None for e in fin))
                    k["%s_%s_%s_draws_done" % (mk, ins, p)] = str(len(fin))
    return k


TABLE_NAMES = ("rq1-table1", "rq4-main", "rq4-draws-22-24", "rq4-per-draw", "rq2-cap4",
               # paper tables (tools/paper_tables.py); markers accepted, existing output unchanged
               "rq3-m2-vs-bh", "rq3-m3-vs-bh-time", "rq5-replay", "rq5-m1-rounds", "rq4-cut", "rq6-pool-cost",
               "paper-main-groups", "rq6-three-draws", "rq6-helper-source", "rq6-cti-alignment", "rq4-cut-same-six")
TABLE_LINE_RE = re.compile(r"^\s*<!--\s*TABLE:(.*?)\s*-->\s*$")
KEY_RE = re.compile(r"\{\{\s*([A-Za-z0-9_]+)\s*\}\}")


def assemble(template, tables, keys):
    """Replace whole-line <!-- TABLE:<name> --> markers and {{key}} placeholders; unknown ones raise.

    Table names: rq1-table1, rq4-main (six draws), rq4-draws-22-24, rq4-per-draw, rq2-cap4 (tables/<name>.md).
    Keys: see build_report_keys' docstring; the current values are written to tables/summary-keys.txt.
    """
    out = []
    for n, line in enumerate(template.splitlines(), 1):
        m = TABLE_LINE_RE.match(line)
        if m:
            name = m.group(1).strip()
            if name not in tables:
                raise RecordError("template line %d: unknown table marker %r" % (n, name))
            out.append(tables[name].rstrip("\n"))
            continue
        if "<!-- TABLE:" in line or "<!--TABLE:" in line:
            raise RecordError("template line %d: table marker must be on its own line" % n)

        def sub(mm):
            if mm.group(1) not in keys:
                raise RecordError("template line %d: unknown key {{%s}}" % (n, mm.group(1)))
            return str(keys[mm.group(1)])
        line = KEY_RE.sub(sub, line)
        if "{{" in line or "}}" in line:
            raise RecordError("template line %d: malformed placeholder: %r" % (n, line))
        out.append(line)
    return "\n".join(out) + "\n"


# ----------------------------------------------------------------- main

def paper_tables_error():
    """The RecordError class of paper_tables, once imported (a class that never matches before)."""
    mod = sys.modules.get("paper_tables")
    return mod.RecordError if mod is not None else RecordError


def main(argv=None):
    here = os.path.dirname(os.path.abspath(__file__))
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", default=default_root(here), help="records root (holds all8-rerun-2026-12-07/)")
    ap.add_argument("--out", default=os.path.join(os.path.dirname(here), "tables"))
    ap.add_argument("--with-stage4", action="store_true", help="accepted; stage 4 is always read")
    ap.add_argument("--assemble", action="store_true", help="assemble REPORT.md (also the default)")
    ap.add_argument("--no-assemble", action="store_true", help="write the tables only")
    ap.add_argument("--layout", choices=("local", "repo"), default="local",
                    help="paths in notes as in the workspace (default) or as in the repository")
    ap.add_argument("--template-out", default=None,
                    help="with --layout repo: also write the template with repository paths to this file")
    args = ap.parse_args(argv)
    lay = (lambda text, name: to_repo_layout(text, name)) if args.layout == "repo" else (lambda text, name: text)
    n_root = os.path.join(args.root, "all8-rerun-2026-12-07")
    try:
        if not os.path.isdir(n_root):
            raise RecordError("missing records root: %s" % n_root)
        stage4 = load_stage4(n_root)  # default; --with-stage4 is accepted for compatibility
        cf = cfinal_corrections(n_root)

        def cfnote(draws, arms):
            return cfinal_note(cf, draws, arms)
        rq1, forks, queues = collect_rq1(n_root, cf)
        rq4 = collect_rq4(n_root, cf)
        rq4_header = rq4[RQ4_DRAWS[0]]["header"]
        six = collect_rq4_six(n_root, rq4_header, cf)
        six_keys = build_rq4_six_keys(six, rq4_header)
        six_issues = rq4_six_checks(six, rq4_header)
        rq2, rq2_warn, rq2_xcheck = collect_rq2(n_root, rq1)
        report_keys = build_report_keys(rq1, rq4, rq2, stage4)
        sys.path.insert(0, here)
        import paper_tables
        p2lists = {d: load_json(os.path.join(n_root, "stage-2/pools/d%d-p2list.json" % d)) for d in RQ1_DRAWS}
        paper, paper_keys, paper_summary = paper_tables.build(n_root, args.root, rq1, stage4, p2lists, cf, cfnote)
        rq1_text = render_rq1(rq1, forks, queues, stage4, stage4_shown(n_root, stage4), cf)
        paper2, paper2_keys, paper2_summary = paper_tables.build2(n_root, args.root, rq1, stage4, rq4, rq1_text, cfnote)
        overlap2 = set(paper2_keys) & set(paper_keys)
        if overlap2:
            raise RecordError("second paper keys overlap the first: %s" % sorted(overlap2))
        paper.update(paper2)
        paper_keys.update(paper2_keys)
        paper_summary["second_set"] = paper2_summary
    except (RecordError, paper_tables_error()) as e:
        sys.stderr.write("make_tables: REFUSED: %s\n" % e)
        return 2

    os.makedirs(args.out, exist_ok=True)
    try:
        texts = {"rq1-table1": rq1_text, "rq4-draws-22-24": render_rq4(rq4, cf),
                 "rq4-main": render_rq4_six(six, rq4_header, cf),
                 "rq4-per-draw": render_rq4_per_draw(six, rq4_header, cf),
                 "rq2-cap4": render_rq2(rq2, rq2_xcheck)}
        texts.update(paper)
        texts = {name: lay(text, name) for name, text in texts.items()}
    except RecordError as e:
        sys.stderr.write("make_tables: REFUSED: %s\n" % e)
        return 2
    for name in ("rq1-table1", "rq4-draws-22-24", "rq4-main", "rq4-per-draw"):
        with open(os.path.join(args.out, name + ".md"), "w") as f:
            f.write(texts[name])
    overlap = set(six_keys) & set(report_keys)
    if overlap:
        sys.stderr.write("make_tables: REFUSED: six-draw keys would overwrite existing keys: %s\n" % sorted(overlap))
        return 2
    report_keys.update(six_keys)
    overlap = set(paper_keys) & set(report_keys)
    if overlap:
        sys.stderr.write("make_tables: REFUSED: paper keys would overwrite existing keys: %s\n" % sorted(overlap))
        return 2
    report_keys.update(paper_keys)
    for name in paper:
        with open(os.path.join(args.out, name + ".md"), "w") as f:
            f.write(texts[name])
    with open(os.path.join(args.out, "rq2-cap4.md"), "w") as f:
        f.write(texts["rq2-cap4"])
    with open(os.path.join(args.out, "summary-keys.txt"), "w") as f:
        f.write("# {{key}} values for REPORT.template.md (generated by tools/make_tables.py;\n"
                "# key meanings in build_report_keys' docstring)\n")
        for key in sorted(report_keys):
            f.write("%s = %s\n" % (key, report_keys[key]))

    header = rq4[RQ4_DRAWS[0]]["header"]
    rq4_summary, rq4_recompute_mismatch = {}, []
    for j, col in enumerate(header):
        rq4_summary[col] = {"proved": {str(d): rq4[d]["summary"]["Proved (of 18)"][j] for d in RQ4_DRAWS},
                            "total_s": {str(d): rq4[d]["summary"]["Total time of the nine instructions (s)"][j]
                                        for d in RQ4_DRAWS}}
        for d in RQ4_DRAWS:
            n, tot = recompute_rq4(rq4[d])[j]
            if n != rq4_summary[col]["proved"][str(d)] or abs(tot - rq4_summary[col]["total_s"][str(d)]) > 9:
                rq4_recompute_mismatch.append({"draw": d, "column": col, "table": [rq4_summary[col]["proved"][str(d)],
                                               rq4_summary[col]["total_s"][str(d)]], "recomputed": [n, tot]})
    # BH alone in the RQ4 tables against the p2list records
    bh_col = header.index("BH alone") if "BH alone" in header else None
    rq4_bh_vs_p2 = []
    if bh_col is not None:
        for d in RQ4_DRAWS:
            for ins in INSTRUCTIONS:
                for p in PROPS:
                    t = rq4[d]["rows"][(ins, p)][bh_col][0]
                    r = rq1["BH"][d][ins][p]
                    r = None if r is None else int(r + 0.5)
                    if t != r:
                        rq4_bh_vs_p2.append({"draw": d, "ins": ins, "prop": p, "table": t, "p2list": r})

    def counts(method):
        per = {str(d): count_proved(rq1[method][d])[0] for d in RQ1_DRAWS}
        both = {str(d): count_proved(rq1[method][d])[1] for d in RQ1_DRAWS}
        return {"proved_of_18": per, "both_of_9": both, "proved_of_54": sum(per.values())}

    cls_counts = {}
    for method in ("BH", "M3"):
        c = {}
        for u in rq2:
            lab = u["vs_cap2"][method]["label"]
            key = "n/a" if lab.startswith("n/a") else ("no change" if lab == "no change" else
                                                       "+".join(k for k in ("gained", "later") if k in lab))
            c[key] = c.get(key, 0) + 1
        cls_counts[method] = c
    summary = {
        "generator": ("report-all8-2026-12-07/tools/make_tables.py" if args.layout == "local" else
                      "report/all8-rerun-2026-12-07/tools/make_tables.py"),
        "rq1": {"draws": RQ1_DRAWS, "BH": counts("BH"), "M3": counts("M3"),
                "stage4": {m: {str(d): {ins: stage4[m][d][ins] for ins in INSTRUCTIONS} for d in STAGE4_DRAWS}
                           for m in STAGE4_METHODS},
                "stage4_cells_done": stage4_done(stage4),
                "fork_units": forks,
                "queue_over_30s": [{k: q[k] for k in ("unit", "label", "queue_seconds", "run_id", "file")} for q in queues]},
        "rq4": {"draws": RQ4_DRAWS, "columns": rq4_summary,
                "recompute_mismatch": rq4_recompute_mismatch, "bh_alone_vs_p2list_mismatch": rq4_bh_vs_p2},
        "rq2": {"units": [{"unit": u["unit"], "rounds_used": u["rounds_used"], "end": u["end"],
                           "helpers_certified": u["helpers_certified"],
                           "vs_cap2": {m: u["vs_cap2"][m]["label"] for m in ("BH", "M3")}} for u in rq2],
                "classification_counts": cls_counts, "warnings": rq2_warn,
                "fork_units": {u["unit"]: u["fork"] for u in rq2 if "fork" in u},
                "crosscheck_mismatch": [x for x in rq2_xcheck if not x["agree"]],
                "crosscheck_n": len(rq2_xcheck)},
        "rq4_six": {"draws": RQ4_SIX_DRAWS,
                    "finished": [d for d in RQ4_SIX_DRAWS if six[d]["table"] is not None],
                    "pending": [d for d in RQ4_SIX_DRAWS if six[d]["table"] is None],
                    "checks": six_issues,
                    "substitutions": {str(d): [{"case": sb["case"], "used_root": sb["used_root"], "replaced": n}
                                               for sb, n in six[d]["substitutions"]] for d in RQ4_SIX_DRAWS}},
        "report_keys": report_keys,
        "paper": paper_summary,
    }
    with open(os.path.join(args.out, "summary.json"), "w") as f:
        json.dump(summary, f, indent=1, sort_keys=True)
        f.write("\n")
    for w in six_issues:
        sys.stderr.write("make_tables: rq4 check: %s\n" % w)
    pend = [d for d in RQ4_SIX_DRAWS if six[d]["table"] is None]
    if pend:
        print("rq4: draws %s pending (no finish table yet)" % ", ".join(map(str, pend)))
    for w in rq2_warn:
        sys.stderr.write("make_tables: warning: %s\n" % w)
    print("wrote %s" % args.out)
    if args.no_assemble and not args.assemble:
        return 0
    report_dir = os.path.dirname(os.path.abspath(args.out))
    tpath = os.path.join(report_dir, "REPORT.template.md")
    if not os.path.isfile(tpath):  # repository layout: the template sits with the tools
        tpath = os.path.join(here, "REPORT.template.md")
    if not os.path.isfile(tpath):
        print("assemble: skipped, no template at %s" % tpath)
        return 0
    try:
        tables = {}
        for name in TABLE_NAMES:
            with open(os.path.join(args.out, name + ".md")) as f:
                tables[name] = f.read()
        with open(tpath) as f:
            template = f.read()
        text = lay(assemble(template, tables, report_keys), "REPORT.md")
        if args.template_out:
            if args.layout != "repo":
                raise RecordError("--template-out needs --layout repo")
            with open(args.template_out, "w") as f:
                f.write(to_repo_layout(template, "REPORT.template.md"))
    except RecordError as e:
        sys.stderr.write("make_tables: REFUSED (assemble): %s\n" % e)
        return 2
    with open(os.path.join(report_dir, "REPORT.md"), "w") as f:
        f.write(text)
    print("assembled %s" % os.path.join(report_dir, "REPORT.md"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
