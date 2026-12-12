#!/usr/bin/env python3
"""Raw-data book for the SERV experiments (stdlib only).

Every number of the paper's SERV experiments, one stored value per run, each with the record it is read from.
Nothing is counted across runs, summed, averaged or turned into a share. Writes, into --out (default: raw/ next to
tools/),

    RAW-DATA.md     readable tables A-F, each followed by "How to read a value"
    raw-index.csv   one row per value shown, with file, field, formula, operands (paths relative to the records root)

Before writing, every index row is re-read by the independent reader tools/raw_verify.py (it gets only file, field,
operands and formula id from the row); any difference refuses the write (exit 2). Records are read as JSON / text
only; nothing from an experiment tree is imported or executed. The records root holds all8-rerun-2026-12-07/ and
boundary-rfram-2026-12-01/ (default: the workspace two levels above this file, or experiments/ of the repository
when the tools sit in report/all8-rerun-2026-12-07/tools/). --copy-to DIR also copies both files to DIR.

    python3 -I <tools>/raw_book.py --stamp "$(date)" [--root ROOT] [--out DIR] [--layout local|repo] [--copy-to DIR]
"""

import argparse
import calendar
import csv
import decimal
import glob
import io
import json
import os
import re
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import raw_verify  # noqa: E402  (independent reader, used only for the round trip)

LIMIT = 1800.0
DASH = "—"
RECORDS = "all8-rerun-2026-12-07"
INS = ["add", "xori", "srai", "jalr", "sw", "bge", "andi", "sb", "slt"]
PROPS = ["rd", "pc"]
MAIN_DRAWS = [22, 23, 24]
S4_DRAWS = [41, 42, 43]
S4_KIND = {"B0": "b0", "BC": "bc", "M1": "m1r"}
SIX = ["add", "xori", "srai", "jalr", "sw", "bge"]
CAP4_UNITS = ["add-31", "xori-31", "sw-31", "bge-31", "jalr-31", "add-32", "xori-32", "sw-32", "bge-32", "jalr-32",
              "bge-33", "bge-34", "bge-35"]
M1_ROUNDS = {  # Table 4 of the December 3 report, as in paper_tables.M1_ROUNDS_CELLS
    "cap 2": {"add": ("stage-i", "ri-m1r-add-2", "stage-o", "ro-m1r-add-1"),
              "xori": ("stage-i", "ri-m1r-xori-1", "stage-o", "ro-m1r-xori-1"),
              "sw": ("stage-i", "ri-m1r-sw-1", "stage-o", "ro-m1r-sw-1"),
              "bge": ("stage-i", "ri-m1r-bge-1", "stage-o", "ro-m1r-bge-1")},
    "cap 4": {i: ("stage-w", "rw-m1r-%s-1" % i, "stage-w", "rw-m1r-%s-2" % i) for i in ("add", "xori", "sw", "bge")},
}
S5_ORDER = (["B-35-all"] + ["B-35-wo%d" % k for k in range(1, 7)] + ["C-35-nec"]
            + ["A-%d-own" % u for u in (31, 32, 33, 34)] + ["D-%d-own" % u for u in (22, 23, 24)]
            + ["A-%d-align" % u for u in (31, 32, 33, 34)] + ["D-%d-align" % u for u in (22, 23, 24)]
            + ["E-%d" % u for u in (31, 32, 33, 34, 22, 23, 24)])
SET_CELL = {"add": "rx-bc-add-rcasf-n10-1", "bge": "rx-bc-bge-rcasf-n10-1"}  # runs that learned the Cut 2 sets
PC_SIGNAL ="wrapper.uut.cpu.gen_debug.debug.pc"
CTI_A = [22, 23, 24, 31, 32, 33, 34, 35]
CSV_FIELDS = ["table", "column", "instruction", "quantity", "draw_shown", "draw_id", "value", "status", "source",
              "file", "field", "operands", "formula", "not_local", "note"]
B0_TARGET = "<embedded>::testbench.checker_inst.o_%s_wdata_match"
VERDICT = re.compile(r'The property "[^"]*\.o_(rd|pc)_wdata_match" was (\w+) in ')
TARGET = {"rd": "o_rd_wdata_match", "pc": "o_pc_wdata_match"}


class BookError(Exception):
    pass


def default_root(here):
    """Records root: the workspace two levels above the tools, or <repository>/experiments when the tools sit in
    <repository>/report/all8-rerun-2026-12-07/tools."""
    cands = [os.path.dirname(os.path.dirname(here)),
             os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(here))), "experiments")]
    for c in cands:
        if os.path.isdir(os.path.join(c, RECORDS, "stage-4", "checks")):  # not the report directory of that name
            return c
    return cands[0]


def whole(x):
    """Whole seconds, half up, thousands separator; None or above 1,800 s -> dash (not proved in the budget)."""
    if x is None:
        return DASH
    x = float(x)
    if x > LIMIT:
        return DASH
    return "{:,}".format(int(x + 0.5))


def d1(x):
    return "{:,.1f}".format(float(x))


def d1h(x):
    """One decimal, half up, rounded once from the value's shortest repr (exact for millisecond differences)."""
    return "{:,}".format(decimal.Decimal(repr(float(x))).quantize(decimal.Decimal("0.1"),
                                                                   rounding=decimal.ROUND_HALF_UP))


def d2(x):
    return "{:,.2f}".format(float(x))


def P(*segs):
    out = []
    for s in segs:
        s = str(s)
        if s.startswith("[") and s.endswith("]") and "=" in s:
            out.append(s)
        else:
            out.append(s.replace("~", "~0").replace("/", "~1"))
    return "/" + "/".join(out)


def time_status(v):
    if v == DASH:
        return "not proved in 1,800 s"
    if v == "false cex":
        return "false counterexample"
    return "proved"


class Book:
    def __init__(self, w):
        self.w = w
        self.n = os.path.join(w, "all8-rerun-2026-12-07")
        self.b = os.path.join(w, "boundary-rfram-2026-12-01")
        self.rows = []
        self._cache = {}
        self.internal = []  # record-vs-record differences found while building (reported, not reconciled)
        self.ambiguous = []  # values stored at a precision that leaves the shown value open
        self.settled = []  # check-record values with a tenth of 5, settled from the run's own record
        self.rounding = []  # one-decimal values where rounding the unrounded original once would differ
        self.cfinal = []  # conditional finals credited at their verdict stamp (report rule)
        self.md = []

    # ------------------------------------------------------------ loading
    def J(self, path):
        if path not in self._cache:
            if not os.path.isfile(path):
                raise BookError("missing record: %s" % path)
            with open(path) as f:
                text = f.read()
            if path.endswith(".out"):
                self._cache[path] = json.loads(text[text.index("{"):])
            elif path.endswith(".jsonl"):
                self._cache[path] = [(k + 1, json.loads(l)) for k, l in enumerate(text.split("\n")) if l.strip()]
            else:
                self._cache[path] = json.loads(text)
        return self._cache[path]

    def rel(self, path):
        return os.path.relpath(path, self.w)

    def add(self, table, column, ins, qty, draw_shown, draw_id, value, status, path, field, formula,
            operands=(), source="original", not_local="", note=""):
        if not os.path.isfile(path):
            raise BookError("cited file missing: %s" % path)
        for p, _ in operands:
            if not os.path.isfile(p):
                raise BookError("cited operand file missing: %s" % p)
        self.rows.append({"table": table, "column": column, "instruction": ins, "quantity": qty,
                          "draw_shown": str(draw_shown), "draw_id": str(draw_id), "value": value, "status": status,
                          "source": source, "file": self.rel(path), "field": field,
                          "operands": " | ".join("%s#%s" % (self.rel(p), q) for p, q in operands),
                          "formula": formula, "not_local": not_local, "note": note})
        return value

    # ------------------------------------------------------------ paths
    def s1_cell(self, ins, d):
        return os.path.join(self.n, "stage-1/tools-global/roots/%s-%d/client/cells/a8-g-%s-%d" % (ins, d, ins, d))

    def p2list(self, d, T=600):
        return os.path.join(self.n, "stage-2/pools/d%d-p2list%s.json" % (d, "" if T == 600 else "-T450"))

    def s4_draw(self, kind, ins, d):
        rid = "a8-%s-%s-%d" % (kind, ins, d + 10)
        return d + 10 if os.path.exists(os.path.join(self.n, "stage-4/repeat-registered", rid)) else d

    # ------------------------------------------------------------ single values
    def v_b0(self, table, ins, p, j, d):
        dd = self.s4_draw("b0", ins, d)
        cpath = os.path.join(self.n, "stage-4/checks/a8-b0-%s-%d.json" % (ins, dd))
        rec = self.J(cpath)
        if rec.get("valid") is not True:
            raise BookError("%s not valid" % cpath)
        path = os.path.join(self.n, "stage-4/b0-1800-d%d/serv_insn_%s/b0.json" % (dd, ins))
        t = self.J(path)["classification"]["targets"][B0_TARGET % p]
        raw = t.get("determined_seconds_from_anchor")
        ok = t.get("label") in ("proven", "proved") and raw is not None and raw <= LIMIT
        v = whole(raw) if ok else DASH
        cs = rec["credit_seconds"][p]
        if (cs is None) != (not ok) or (ok and round(raw, 1) != cs):
            raise BookError("%s %s: b0.json %r (label %s) and check record %r disagree" % (path, p, raw,
                                                                                         t.get("label"), cs))
        if cs is not None and int(round(cs * 10)) % 10 == 5:
            self.settled.append("B0 %s %s draw %d: check record %.1f s (0.1 s); b0.json %s s -> %s (rounding the "
                                "check record again would give %s)" % (ins.upper(), p.upper(), dd, cs, raw, v,
                                                                      whole(cs)))
        return self.add(table, "B0", ins, p.upper(), j, dd, v, time_status(v), path,
                        P("classification", "targets", B0_TARGET % p), "b0",
                        note="validity from %s" % self.rel(cpath)), dd

    def v_s4cut(self, table, col, ins, p, j, d):
        kind = S4_KIND[col]
        dd = self.s4_draw(kind, ins, d)
        cid = "a8-%s-%s-%d" % (kind, ins, dd)
        chk = self.J(os.path.join(self.n, "stage-4/checks/%s.json" % cid))
        vr = chk.get("valid_reading")
        if chk.get("valid") is not True or vr is False or (isinstance(vr, str) and not vr.startswith("valid")):
            raise BookError("%s is not valid" % cid)
        path = os.path.join(self.n, "stage-4/cells/%s/fresh.json" % cid)
        c = self.J(path)["credit"][p]
        v = self._credit(c)
        cs = chk["credit_seconds"][p]
        if whole(cs) != v and not (v == "false cex" and cs is None):
            self.internal.append("%s %s: fresh.json credit %s (%s s unrounded) but check record credit_seconds %s "
                                 "(shown %s)" % (cid, p.upper(), v, c.get("offset_seconds"), cs, whole(cs)))
        return self.add(table, col, ins, p.upper(), j, dd, v, time_status(v), path, P("credit", p), "credit"), dd

    @staticmethod
    def _credit(c):
        if c.get("credited") is True:
            return whole(c["offset_seconds"])
        if c.get("label") == "abstract_cex_unresolved":
            return "false cex"
        return DASH

    def stamp_ref(self, spath, cpath, kind, branch, prop):
        """A final's determination stamp: (seconds, file, field, operands). Stamp = dispatch_t of the final in
        cell.json + (t of the last verdict line of the target in the stamp file - t of its wrapper_start line)."""
        rows = self.J(spath)
        ws = [(ln, e) for ln, e in rows if e.get("event") == "wrapper_start"]
        vs = [(ln, e, m) for ln, e in rows for m in [VERDICT.search(e.get("line", "") if e.get("event") == "log"
                                                                     else "")] if m and m.group(1) == prop]
        if len(ws) != 1 or not vs:
            raise BookError("%s: %d wrapper_start lines, %d verdict lines for %s" % (spath, len(ws), len(vs), prop))
        ln, e, m = vs[-1]
        if m.group(2) != "proven":
            raise BookError("%s: last verdict of %s is %s" % (spath, prop, m.group(2)))
        f = self.J(cpath)["branches"][branch][kind]["dispatch_t"]
        raw = float(f) + (float(e["t"]) - float(ws[0][1]["t"]))
        return raw, spath, "line:%d" % ln, [(spath, "line:%d" % ws[0][0]),
                                            (cpath, P("branches", branch, kind, "dispatch_t"))]

    def bh_value(self, ins, d, p):
        """BH alone for one property: dict(v, raw, path, field, formula, ops, kind, stage)."""
        cpath = os.path.join(self.s1_cell(ins, d), "cell.json")
        cell = self.J(cpath)
        cr = cell["pair"]["arms"]["bh"]["credited"]
        ppath = self.p2list(d)
        e = self.J(ppath)["bh_alone"][ins]
        if e.get("technically_valid") is not True:
            raise BookError("%s: bh_alone.%s not technically_valid" % (ppath, ins))
        how = e["how"].get(p, "")
        st = cr[p]["stage"] if p in cr else None
        if "determination stamp" in how:
            if not st.startswith("final-"):
                raise BookError("%s-%d %s: stamp credit at stage %s" % (ins, d, p, st))
            branch = st.split("-", 1)[1]
            spath = os.path.join(self.n, "stage-1/global/%s-%d/stamps/a8-g-%s-%d-final-%s.jsonl"
                                 % (ins, d, ins, d, branch))
            raw, path, field, ops = self.stamp_ref(spath, cpath, "final", branch, p)
            if e[p] is None or abs(raw - e[p]) > 0.0005 + 1e-9:
                raise BookError("%s-%d %s: stamp %.4f, p2list %r" % (ins, d, p, raw, e[p]))
            return {"v": whole(raw), "raw": raw, "path": path, "field": field, "formula": "stamp:%s" % p,
                    "ops": ops, "kind": "stamp", "stage": st}
        if st is not None and st.startswith("final"):
            raise BookError("%s-%d %s: final credit without a stamp in p2list (%s)" % (ins, d, p, how))
        if st is not None and st.startswith("cfinal"):
            return self.cfinal_value(cpath, ins, d, "bh", p, e[p])
        raw = cr[p]["t"] if p in cr else None
        v = whole(raw)
        if whole(e[p]) != v:
            self.internal.append("BH %s-%d %s: cell.json %s, p2list %s" % (ins, d, p.upper(), v, whole(e[p])))
        return {"v": v, "raw": raw, "path": cpath, "field": P("pair", "arms", "bh", "credited"),
                "formula": "credited_obj:%s" % p, "ops": [], "kind": "cred", "stage": st}

    def cfinal_value(self, cpath, ins, d, arm, p, p2val=None):
        """Report rule: a property credited in a conditional final (`cfinal-bh`, `cfinal-m2`) is credited at its
        verdict stamp, read from the stamp file of that final (the stored t is the call end)."""
        c = self.J(cpath)["pair"]["arms"][arm]["credited"][p]
        if c["stage"] != "cfinal-" + arm:
            raise BookError("%s: %s credit at stage %s" % (cpath, arm, c["stage"]))
        if p2val is not None and abs(float(p2val) - float(c["t"])) > 0.0005 + 1e-9:
            raise BookError("%s-%d %s: p2list %r is not the stored call end %r" % (ins, d, p, p2val, c["t"]))
        spath = os.path.join(self.n, "stage-1/global/%s-%d/stamps/a8-g-%s-%d-cfinal-%s.jsonl" % (ins, d, ins, d, arm))
        raw, path, field, ops = self.stamp_ref(spath, cpath, "cfinal", arm, p)
        if raw > float(c["t"]):
            raise BookError("%s: stamp %.3f after the call end %.3f" % (spath, raw, c["t"]))
        key = "%s %s-%d %s" % ("BH" if arm == "bh" else "M2", ins, d, p.upper())
        if key not in [x[0] for x in self.cfinal]:
            self.cfinal.append((key, "%s %s-%d %s (`cfinal-%s`): verdict stamp %s s -> %s; stored call end %s s "
                                     "-> %s (`%s`, `%s`)" % ("BH" if arm == "bh" else "M2", ins, d, p.upper(), arm,
                                                             "{:,.3f}".format(raw), whole(raw),
                                                             "{:,.3f}".format(float(c["t"])), whole(c["t"]),
                                                             self.rel(spath), self.rel(cpath))))
        return {"v": whole(raw), "raw": raw, "path": path, "field": field, "formula": "stamp:%s" % p,
                "ops": ops, "kind": "stamp", "stage": c["stage"]}

    def v_bh(self, table, column, ins, p, j, d):
        b = self.bh_value(ins, d, p)
        note = "credited stage %s" % b["stage"] if b["stage"] else ""
        return self.add(table, column, ins, p.upper(), j, d, b["v"], time_status(b["v"]), b["path"], b["field"],
                        b["formula"], b["ops"], note=note)

    def v_m2(self, table, ins, p, j, d):
        cpath = os.path.join(self.s1_cell(ins, d), "cell.json")
        pair = self.J(cpath)["pair"]
        cls = pair["classification"]
        if cls == "identical_downstream":
            b = self.bh_value(ins, d, p)
            self.add(table, "M2", ins, p.upper(), j, d, b["v"], "same run as BH", b["path"], b["field"], b["formula"],
                     b["ops"], note="pair.classification identical_downstream in %s" % self.rel(cpath))
            return b["v"], "same"
        if cls != "paired_conditional":
            raise BookError("%s: unknown classification %r" % (cpath, cls))
        m2 = pair["arms"]["m2"]["credited"]
        v = whole(m2[p]["t"]) if p in m2 else DASH
        if p in m2 and m2[p]["stage"] == "p0":
            bh = self.bh_value(ins, d, p)["v"]
            if bh != v:
                raise BookError("%s: M2 p0 credit %s differs from BH %s" % (cpath, v, bh))
            self.add(table, "M2", ins, p.upper(), j, d, v, "same run as BH", cpath, P("pair", "arms", "m2", "credited"),
                     "credited_obj:%s" % p, note="paired_conditional unit; credited at stage p0, before the fork")
            return v, "same"
        st = m2[p]["stage"] if p in m2 else None
        if st is not None and st.startswith("cfinal"):
            b = self.cfinal_value(cpath, ins, d, "m2", p)
            self.add(table, "M2", ins, p.upper(), j, d, b["v"], time_status(b["v"]) + " (M2 branch)", b["path"],
                     b["field"], b["formula"], b["ops"],
                     note="paired_conditional unit (fork at %.1f s); M2 branch, stage %s; verdict stamp of the "
                          "conditional final (report rule); stored call end %.3f s" % (pair["fork_t"], st,
                                                                                     m2[p]["t"]))
            return b["v"], "fork"
        if st is not None:
            raise BookError("%s: M2 branch credit at stage %s" % (cpath, st))
        self.add(table, "M2", ins, p.upper(), j, d, v, time_status(v) + " (M2 branch)", cpath,
                 P("pair", "arms", "m2", "credited"), "credited_obj:%s" % p,
                 note="paired_conditional unit (fork at %.1f s); M2 branch, nothing credited" % pair["fork_t"])
        return v, "fork"

    def v_m3(self, table, ins, p, j, d):
        cdir = os.path.join(self.n, "stage-1/m2c/cells/a8-m2c-%s-%d" % (ins, d))
        return self.m3_add(table, "M3", ins, p, j, d, cdir)

    def m3_add(self, table, column, ins, p, j, d, cdir):
        """M3 credit = earliest of prefix, learner and cut final (stage-1 protocol, Credit): audit.json
        /recomputed/credit/<p>; m2c.json /credit/<p> holds only learner and final and is checked against sources."""
        path = os.path.join(cdir, "audit.json")
        a = self.J(path)
        if a.get("ok") is not True:
            raise BookError("%s not ok" % path)
        c = a["recomputed"]["credit"][p]
        v = self._credit(c)
        src = c.get("sources") or {}
        cand = [x for x in (src.get("prefix"), src.get("learner"), src.get("final")) if x is not None]
        if c.get("credited") is True and (not cand or abs(min(cand) - c["offset_seconds"]) > 1e-6):
            self.internal.append("M3 %s %s: audit offset %s is not the earliest source %s" % (
                os.path.basename(cdir), p.upper(), c["offset_seconds"], src))
        m = self.J(os.path.join(cdir, "m2c.json"))["credit"][p]
        for k in ("learner", "final"):
            if (m.get("sources") or {}).get(k) != src.get(k):
                self.internal.append("M3 %s %s: sources.%s differs between m2c.json and audit.json" % (
                    os.path.basename(cdir), p.upper(), k))
        return self.add(table, column, ins, p.upper(), j, d, v, time_status(v), path, P("recomputed", "credit", p),
                        "credit", note="credited stage %s" % c.get("stage") if c.get("credited") else "")

    # ============================================================ Table A
    def table_a(self):
        cols = ["B0", "BC", "M1", "BH", "M2", "M3"]
        res = {}
        marks = {}
        for ins in INS:
            for p in PROPS:
                for col in cols:
                    vals = []
                    for j in range(3):
                        mk = ""
                        if col == "B0":
                            v, dd = self.v_b0("A", ins, p, j + 1, S4_DRAWS[j])
                            mk = "‡" if dd != S4_DRAWS[j] else ""
                        elif col in ("BC", "M1"):
                            v, dd = self.v_s4cut("A", col, ins, p, j + 1, S4_DRAWS[j])
                            mk = "‡" if dd != S4_DRAWS[j] else ""
                        elif col == "BH":
                            v = self.v_bh("A", "BH", ins, p, j + 1, MAIN_DRAWS[j])
                        elif col == "M2":
                            v, how = self.v_m2("A", ins, p, j + 1, MAIN_DRAWS[j])
                            mk = "§" if how == "same" else "¶"
                        else:
                            v = self.v_m3("A", ins, p, j + 1, MAIN_DRAWS[j])
                        vals.append(v)
                        marks[(col, ins, p, j)] = mk
                    res[(col, ins, p)] = vals
        self.A = res
        L = ["## Table A. Main comparison", "",
             "Seconds on the case clock; one value per draw, `t1 / t2 / t3`; `%s` = not proved inside 1,800 s." % DASH,
             "",
             "Draws: B0, BC, M1 = record draws 41 / 42 / 43, except BC ADD, XORI, SRAI, JALR, whose third value is "
             "the registered technical repeat, record draw 53 (marked ‡). BH, M2, M3 = record draws 22 / 23 / 24. "
             "M2: § = the M2 run is the BH run (same value as BH); ¶ = M2's own branch after a fork "
             "(see notes).", "",
             "| Case | Prop. | " + " | ".join(cols) + " |", "|---|---|" + "---|" * len(cols)]
        for ins in INS:
            for p in PROPS:
                cells = []
                for col in cols:
                    cells.append(" / ".join(res[(col, ins, p)][j] + marks[(col, ins, p, j)] for j in range(3)))
                L.append("| %s | %s | %s |" % (ins.upper(), p.upper(), " | ".join(cells)))
        forks = []
        for d in MAIN_DRAWS:
            for ins in INS:
                pair = self.J(os.path.join(self.s1_cell(ins, d), "cell.json"))["pair"]
                if pair["classification"] == "paired_conditional":
                    forks.append("%s-%d (fork at %.1f s)" % (ins, d, pair["fork_t"]))
        L += ["", "### How to read a value from the records (Table A)", "",
              "Paths are relative to the workspace root W; `N` = `all8-rerun-2026-12-07`. Every shown second is the "
              "stored value rounded half up to a whole second (`int(x + 0.5)`); a stored value above 1,800 s is shown "
              "as `%s`." % DASH, "",
              "- **B0** (draw d = 41, 42, 43): the run's own record `N/stage-4/b0-1800-d<d>/serv_insn_<case>/b0.json` "
              "(copied from the server), field `/classification/targets/<embedded>::testbench.checker_inst."
              "o_<rd|pc>_wdata_match`: if `label` is `proven` and `determined_seconds_from_anchor` is at most 1,800, "
              "the value is `determined_seconds_from_anchor`; else `%s`. The run is used only if the stage-4 check "
              "record `N/stage-4/checks/a8-b0-<case>-<d>.json` has `valid` true; that record also stores the value, "
              "rounded to 0.1 s (`/credit_seconds/<rd|pc>`), and the builder checks that the two agree." % DASH,
              "- **BC, M1**: `N/stage-4/cells/a8-<bc|m1r>-<case>-<d>/fresh.json`, field `/credit/<rd|pc>`: if "
              "`credited` is true the value is `offset_seconds`; else `%s` (a `label` of `abstract_cex_unresolved` "
              "would be a false counterexample; none occurs at Cut 1). Draw 53 replaces 43 where the file "
              "`N/stage-4/repeat-registered/a8-bc-<case>-53` exists. The cell is used only if "
              "`N/stage-4/checks/<cell>.json` has `valid` true." % DASH,
              "- **BH**: rule per property. Open `N/stage-1/tools-global/roots/<case>-<d>/client/cells/a8-g-<case>-<d>/"
              "cell.json`, field `/pair/arms/bh/credited`. If the property is absent there: `%s`. If its `stage` is "
              "`p0` or `retry`, the value is its `t`. If its `stage` is a final (`final-shared`, "
              "`final-bh`), the credited time is the determination stamp (stage-2 protocol, Inputs): "
              "`/branches/<branch>/final/dispatch_t` of the same cell.json + (`t` of the last line of the stamp file "
              "whose `line` says the property `...o_<rd|pc>_wdata_match` \"was proven\" − `t` of its "
              "`wrapper_start` line), stamp file `N/stage-1/global/<case>-<d>/stamps/a8-g-<case>-<d>-final-<branch>"
              ".jsonl` (copied from the server; `<branch>` = the part of the stage after `final-`). The index gives "
              "the two line numbers. The same value, rounded to 0.001 s, is stored in `N/stage-2/pools/d<d>-p2list"
              ".json` `/bh_alone/<case>/<rd|pc>`; the builder checks that they agree. If its `stage` is a conditional "
              "final (`cfinal-bh`), the report rule credits the verdict stamp in the same way: "
              "`/branches/bh/cfinal/dispatch_t` + (verdict line `t` − `wrapper_start` `t`) in "
              "`N/stage-1/global/<case>-<d>/stamps/a8-g-<case>-<d>-cfinal-bh.jsonl`; cell.json and `bh_alone` store "
              "the call end of that call (listed at the end of this book)." % DASH,
              "- **M2**: M2 and BH share one global helper loop; they part only where a helper was still unproved "
              "at 60 s and the unit took M2's inner decomposition. The cell record says which: `/pair/classification` "
              "in the same cell.json. `identical_downstream` = one downstream final serves both arms: M2's value is "
              "BH's value (§, cited to the same field as BH). `paired_conditional` (fork units: %s): M2's value "
              "is `/pair/arms/m2/credited/<rd|pc>/t`. A credit at stage `p0` precedes the fork and is the same run as "
              "BH (§); a credit after the fork (stage `cfinal-m2`) is M2's own branch (¶): by the report rule its "
              "time is the verdict stamp of that conditional final, `/branches/m2/cfinal/dispatch_t` + (verdict line "
              "`t` − `wrapper_start` `t`) in `N/stage-1/global/<case>-<d>/stamps/a8-g-<case>-<d>-cfinal-m2.jsonl` "
              "(cell.json stores the call end). Absent = `%s`." % (", ".join(forks), DASH),
              "- **M3**: `N/stage-1/m2c/cells/a8-m2c-<case>-<d>/audit.json`, field `/recomputed/credit/<rd|pc>`: "
              "`credited` true -> `offset_seconds`, else `%s`. Rule (stage-1 protocol, Credit): M3's time is the "
              "earliest of three sources, listed in the same object under `sources`: `prefix` (the shared global "
              "loop's P0 / retry credit before the contract is used, from the global cell), `learner` (the contract "
              "learner's own proof) and `final` (dispatch + the cut final's `on_determined` stamp). `m2c.json` "
              "`/credit/<rd|pc>` in the same directory holds only `learner` and `final`; where the prefix is earlier "
              "it shows a later time (e.g. SW RD draw 22: m2c.json 156.9 s, credited 68.6 s from the prefix). The "
              "builder checks that `offset_seconds` equals the smallest non-null source and that `learner` and "
              "`final` agree between the two files." % DASH]
        self.md.append("\n".join(L))

    # ============================================================ Table B
    def guard_complete(self, gpath):
        with open(gpath) as f:
            lines = f.read().split("\n")
        ev = [(k + 1, json.loads(l)) for k, l in enumerate(lines) if l.strip()]
        for idx, (ln, e) in enumerate(ev):
            if e.get("event") != "step_end":
                continue
            nxt = None
            for _, e2 in ev[idx + 1:]:
                if e2.get("event") == "turn_start":
                    nxt = e2.get("kind")
                    break
                if e2.get("event") == "step_start":
                    break
            if nxt != "contract":
                return ln, e
        return None, None

    def contract_value(self, table, col, ins, j, draw_id, fresh_path, guard_path):
        cr = self.J(fresh_path)["credit"]
        labels = [cr[p].get("label") for p in PROPS if cr[p].get("credited") is not True]
        if "abstract_cex_unresolved" not in labels:
            ln, e = self.guard_complete(guard_path)
            if ln is None:
                raise BookError("%s: contract not complete and no false counterexample: no rule for this case"
                                % guard_path)
            v = whole(e["monotonic"] - e["t0"])
            return self.add(table, col, ins, "contract complete at", j, draw_id, v, "contract complete", guard_path,
                            "line:%d/monotonic" % ln, "diff", [(guard_path, "line:%d/t0" % ln)],
                            note="first step_end (seq %s) not followed by a contract turn_start" % e.get("seq"))
        v = "not complete (false cex)"
        return self.add(table, col, ins, "contract complete at", j, draw_id, v, "contract not complete", fresh_path,
                        P("credit", "rd"), "cex_incomplete", [(fresh_path, P("credit", "pc"))])

    def contract_rounds(self, table, col, ins, j, draw_id, guard_path):
        """Contract rounds = guard lines with event turn_start and kind contract. Refuses if this differs from the
        number of step_end events followed (before the next step_start) by a contract turn_start, the count used by
        paper_tables.py for rq4-cut.md."""
        ev = self.J(guard_path)
        n = sum(1 for _, e in ev if e.get("event") == "turn_start" and e.get("kind") == "contract")
        steps = 0
        for idx, (_, e) in enumerate(ev):
            if e.get("event") != "step_end":
                continue
            for _, e2 in ev[idx + 1:]:
                if e2.get("event") == "turn_start":
                    steps += e2.get("kind") == "contract"
                    break
                if e2.get("event") == "step_start":
                    break
        if steps != n:
            raise BookError("%s: %d contract turn_start lines but %d steps followed by a contract round"
                            % (guard_path, n, steps))
        return self.add(table, col, ins, "contract rounds", j, draw_id, str(n), "contract rounds taken", guard_path,
                        "lines:all", "count_contract_rounds", note="lines with event turn_start and kind contract")

    def x_ids(self, ins, kind):
        scratch = None if ins not in SIX else "rx-%s-%s-rcasf-%d" % (kind, ins, 2 if ins == "add" else 1)
        given = "rx-%s-%s-rcasfs-%s-1" % (kind, ins, "add" if ins == "bge" else "bge")
        return scratch, given

    def table_b(self):
        sx = os.path.join(self.b, "stage-x")
        B = {}
        for col, kind in (("BC", "bc"), ("M1", "m1r")):
            for ins in INS:
                c1 = []
                for j, d in enumerate(S4_DRAWS):
                    dd = self.s4_draw(kind, ins, d)
                    cid = "a8-%s-%s-%d" % (kind, ins, dd)
                    v = self.contract_value("B", "%s Cut 1" % col, ins, j + 1, dd,
                                            os.path.join(self.n, "stage-4/cells/%s/fresh.json" % cid),
                                            os.path.join(self.n, "stage-4/runs/%s/guard.jsonl" % cid))
                    c1.append(v + ("‡" if dd != d else ""))
                B[(col, "cut1", ins, "contract")] = " / ".join(c1)
                for cond, cid in zip(("scratch", "given"), self.x_ids(ins, kind)):
                    cname = "%s Cut 2 %s" % (col, "from scratch" if cond == "scratch" else "contract given")
                    if cid is None:
                        for q in ("rd", "pc", "contract", "rounds", "final"):
                            B[(col, cond, ins, q)] = "n.r."
                        continue
                    fpath = os.path.join(sx, "cells", cid, "fresh.json")
                    fr = self.J(fpath)
                    if fr.get("outcome") != "completed" or fr["final"].get("label") != "final_completed":
                        raise BookError("%s: not a completed cell" % fpath)
                    if cond == "given":
                        want = SET_CELL["add" if ins == "bge" else "bge"]
                        srcs = set((c.get("origin"), c.get("seed_source_cell"))
                                   for c in fr["final"]["report"]["mapping"]["contracts"])
                        if srcs != {("seed", want)}:
                            raise BookError("%s: given contracts come from %s, expected %s" % (fpath, srcs, want))
                    for p in PROPS:
                        v = self._credit(fr["credit"][p])
                        B[(col, cond, ins, p)] = self.add("B", cname, ins, p.upper(), 1, cid, v, time_status(v),
                                                          fpath, P("credit", p), "credit")
                    B[(col, cond, ins, "contract")] = self.contract_value(
                        "B", cname, ins, 1, cid, fpath, os.path.join(sx, "runs", cid, "guard.jsonl"))
                    B[(col, cond, ins, "rounds")] = (self.contract_rounds(
                        "B", cname, ins, 1, cid, os.path.join(sx, "runs", cid, "guard.jsonl")) if cond == "scratch"
                        else "")
                    f = fr["final"]
                    fv = whole(f["dispatch_offset"]) if f.get("launched") is True else "none (%s)" % f.get("reason")
                    B[(col, cond, ins, "final")] = self.add("B", cname, ins, "final proof starts", 1, cid, fv,
                                                            "final dispatch", fpath, P("final"), "final_start")
        learn = []
        for ins in ("add", "bge"):
            cid = SET_CELL[ins]
            fpath = os.path.join(sx, "cells", cid, "fresh.json")
            gpath = os.path.join(sx, "runs", cid, "guard.jsonl")
            fr = self.J(fpath)
            if fr.get("outcome") != "completed":
                raise BookError("%s: not a completed cell" % fpath)
            if any(fr["credit"][p].get("label") == "abstract_cex_unresolved" for p in PROPS):
                raise BookError("%s: a property ends with a false counterexample" % fpath)
            col = "Cut 2 contract learning run"
            r = self.contract_rounds("B", col, ins, 1, cid, gpath)
            t = self.contract_value("B", col, ins, 1, cid, fpath, gpath)
            learn.append((cid, ins, r, t))
        self.B = B
        L = ["## Table B. The two cuts", "",
             "Cut 1 (`rf_ram`): the RD / PC values are Table A's BC and M1 columns (draws 41 / 42 / 43, ‡ = "
             "registered repeat 53); only the contract time is added here. Cut 2 (`rf_ram_if`): one draw per cell, "
             "December 2. From scratch: six instructions (ANDI, SB, SLT not run: `n.r.`). Contract given: nine "
             "instructions. `false cex` = the property ended with a false counterexample (`abstract_cex_unresolved`); "
             "`%s` = not proved inside 1,800 s." % DASH, "",
             "| Case | Row | BC Cut 1 (41 / 42 / 43) | BC Cut 2 from scratch | BC Cut 2 contract given | "
             "M1 Cut 1 (41 / 42 / 43) | M1 Cut 2 from scratch | M1 Cut 2 contract given |",
             "|---|---|---|---|---|---|---|---|"]
        for ins in INS:
            for q, label in (("rd", "RD"), ("pc", "PC"), ("contract", "Contract complete at (s)"),
                             ("rounds", "Contract rounds"), ("final", "Final proof starts (s)")):
                cells = []
                for col in ("BC", "M1"):
                    if q == "contract":
                        cells.append(B[(col, "cut1", ins, "contract")])
                    elif q in PROPS:
                        cells.append("Table A")
                    else:
                        cells.append("")
                    for cond in ("scratch", "given"):
                        cells.append(B[(col, cond, ins, q)])
                L.append("| %s | %s | %s |" % (ins.upper() if q == "rd" else "", label, " | ".join(cells)))
        L += ["", "Cut 2 cells: from scratch `rx-<bc|m1r>-<case>-rcasf-1` (ADD: `rcasf-2`; `rcasf-1` of ADD ended in an "
              "infrastructure failure of its final and is not used); contract given `rx-<bc|m1r>-<case>-rcasfs-bge-1` "
              "(BGE: `rcasfs-add-1`). Contract rounds are shown for the from-scratch cells only.", "",
              "Runs that learned the contract sets given at Cut 2 (separate runs, BC only, at most ten contract rounds, "
              "3,600 s clock): the BGE set comes from `%s` and is given to every `rcasfs-bge-1` cell; the ADD set comes "
              "from `%s` and is given to the two `rcasfs-add-1` cells (BGE). Each given cell names the run in "
              "`X/cells/<cell>/fresh.json`, field `/final/report/mapping/contracts/<k>/seed_source_cell` (the same "
              "run for every given contract of the cell)." % (SET_CELL["bge"], SET_CELL["add"]), "",
              "| Cell | Case | Contract rounds | Contract complete at (s) |", "|---|---|---|---|"]
        L += ["| `%s` | %s | %s | %s |" % (cid, ins.upper(), r, t) for cid, ins, r, t in learn]
        L += ["", "### How to read a value from the records (Table B)", "",
              "`X` = `boundary-rfram-2026-12-01/stage-x` (read-only), `N` = `all8-rerun-2026-12-07`.", "",
              "- **Cut 2 RD / PC**: `X/cells/<cell>/fresh.json`, field `/credit/<rd|pc>`: `credited` true -> "
              "`offset_seconds` (whole seconds, half up); `label` = `abstract_cex_unresolved` -> `false cex`; else "
              "`%s`. The cell is used only if `/outcome` is `completed` and `/final/label` is `final_completed`." % DASH,
              "- **Final proof starts**: same file, `/final/dispatch_offset` (case clock) when `/final/launched` is true.",
              "- **Contract complete at** (Cut 1: `N/stage-4/runs/<cell>/guard.jsonl`; Cut 2: `X/runs/<cell>/"
              "guard.jsonl`): rule by hand — go through the guard file's `step_end` events in order; for each, look "
              "at the following events up to the next `step_start`; the first `step_end` whose following events "
              "contain no `turn_start` of `kind` `contract` is the completion step. Value = that line's `monotonic` "
              "minus its `t0` (both stored on the line; the index gives the line number), whole seconds half up. It "
              "is an upper bound: the step also contains the run after the consumer check. If a property of the cell "
              "ends with `label` `abstract_cex_unresolved` in fresh.json `/credit/<rd|pc>`, the contract is not "
              "complete (shown `not complete (false cex)`), whatever the guard file says. For \"contract given\" the "
              "step contains the re-proof of the given laws; the time to learn the set in a separate run is not "
              "included (it is shown in the table of the runs that learned the sets).",
              "- **Contract rounds** (Cut 2 from scratch and the runs that learned the sets): `X/runs/<cell>/"
              "guard.jsonl`, all lines (index field `lines:all`): the number of lines whose `event` is `turn_start` "
              "and whose `kind` is `contract`. The builder checks that this equals the number of `step_end` events "
              "followed, before the next `step_start`, by a contract `turn_start`.",
              "- **Runs that learned the sets**: `X/cells/<cell>/fresh.json` and `X/runs/<cell>/guard.jsonl` of "
              "`%s` and `%s`; the run is used only if `/outcome` is `completed` and no property ends with `label` "
              "`abstract_cex_unresolved`. Contract complete at: the rule above, on the run's own clock."
              % (SET_CELL["add"], SET_CELL["bge"])]
        self.md.append("\n".join(L))

    # ============================================================ Table C
    def cap4_paths(self, unit):
        g = glob.glob(os.path.join(self.n, "stage-3/tools-global/*/roots/%s/client/cells/a8*-g-%s/cell.json"
                                   % (unit, unit)))
        m = glob.glob(os.path.join(self.n, "stage-3/m2c/cells/a8*-m2c-%s/m2c.json" % unit))
        if len(g) != 1 or len(m) != 1:
            raise BookError("%s: expected one global cell and one m2c record, found %d / %d" % (unit, len(g), len(m)))
        return g[0], m[0]

    def table_c(self):
        listing = os.path.join(self.n, "stage-3/checks/rq2-show-20261208.txt")
        with open(listing) as f:
            ltoks = {l.split()[0]: l.split() for l in f if l.split() and re.match(r"^[a-z]+-\d+$", l.split()[0])}
        C = {}
        L = ["## Table C. Helper rounds", "",
             "### C1. BH and M3 with at most four rounds (stage 3, 13 runs)", "",
             "Seconds on the case clock; `%s` = not proved inside 1,800 s. Per round: helpers proposed / certified "
             "(lengths of the round's stored `candidates` and `certified` lists). Each run is compared (stage-3 "
             "protocol, reading b) with the same instruction's three two-round runs of Table A (BH and M3 columns, "
             "draws 22–24)." % DASH, "",
             "| Run | Rounds used | Proposed / certified per round | BH RD | BH PC | BH final starts | M3 RD | M3 PC | "
             "M3 final starts | Compared with (two rounds, Table A) |", "|---|---|---|---|---|---|---|---|---|---|"]
        for unit in CAP4_UNITS:
            ins, dr = unit.split("-")
            gpath, mpath = self.cap4_paths(unit)
            cell = self.J(gpath)
            bs = cell["ag"]["batches"]
            ru = self.add("C", "BH/M3 cap 4", ins, "rounds used", unit, dr, str(len(bs)), "fact", gpath,
                          P("ag", "batches"), "len")
            per = []
            for k, b in enumerate(bs):
                a = self.add("C", "BH/M3 cap 4", ins, "round %d proposed" % (k + 1), unit, dr, str(len(b["candidates"])),
                             "fact", gpath, P("ag", "batches", k, "candidates"), "len")
                c = self.add("C", "BH/M3 cap 4", ins, "round %d certified" % (k + 1), unit, dr,
                             str(len(b["certified"])), "fact", gpath, P("ag", "batches", k, "certified"), "len")
                per.append("%s / %s" % (a, c))
            cr = cell["pair"]["arms"]["bh"]["credited"]
            bhv = []
            for p, tok in (("rd", 6), ("pc", 7)):
                if p in cr and cr[p]["stage"].startswith("final"):
                    branch = cr[p]["stage"].split("-", 1)[1]
                    cname = os.path.basename(os.path.dirname(gpath))
                    spath = os.path.join(self.n, "stage-3/global/%s/stamps/%s-final-%s.jsonl" % (unit, cname, branch))
                    raw, path, field, ops = self.stamp_ref(spath, gpath, "final", branch, p)
                    v = whole(raw)
                    lv = ltoks[unit][tok - 1]
                    if lv == DASH or whole(float(lv)) != v:
                        raise BookError("%s %s: stamp %.3f, stage-3 listing %s" % (unit, p, raw, lv))
                    bhv.append(self.add("C", "BH cap 4", ins, p.upper(), unit, dr, v, time_status(v), path, field,
                                        "stamp:%s" % p, ops,
                                        note="credited stage %s; the cell's own t is the call end (%.1f s)"
                                             % (cr[p]["stage"], cr[p]["t"])))
                else:
                    v = whole(cr[p]["t"]) if p in cr else DASH
                    bhv.append(self.add("C", "BH cap 4", ins, p.upper(), unit, dr, v, time_status(v), gpath,
                                        P("pair", "arms", "bh", "credited"), "credited_obj:%s" % p,
                                        note="credited stage %s" % cr[p]["stage"] if p in cr else ""))
            branch = "shared" if cell["pair"]["classification"] == "identical_downstream" else "bh"
            br = cell["branches"].get(branch) or {}
            fin = br.get("final")
            if isinstance(fin, dict) and "dispatch_t" in fin:
                dv = "none" if fin["dispatch_t"] is None else whole(fin["dispatch_t"])
                bfs = self.add("C", "BH cap 4", ins, "final proof starts", unit, dr, dv, "final dispatch", gpath,
                               P("branches", branch, "final", "dispatch_t"), "dispatch_or_none")
            else:
                bfs = "none (no BH final launched)"
            m2c = self.J(mpath)
            m3v = [self.m3_add("C", "M3 cap 4", ins, p, unit, dr, os.path.dirname(mpath)) for p in PROPS]
            mfs = self.add("C", "M3 cap 4", ins, "final proof starts", unit, dr,
                           "none" if m2c["final"].get("dispatch") is None else whole(m2c["final"]["dispatch"]),
                           "final dispatch", mpath, P("final", "dispatch"), "dispatch_or_none")
            C[unit] = {"rounds": ru, "per": per, "bh": bhv, "m3": m3v, "bh_final": bfs, "m3_final": mfs,
                       "certified": [len(b["certified"]) for b in bs]}
            L.append("| %s | %s | %s | %s | %s | %s | %s | %s | %s | %s |" % (
                unit, ru, ", ".join(per), bhv[0], bhv[1], bfs, m3v[0], m3v[1], mfs,
                ", ".join("%s-%d" % (ins, d) for d in MAIN_DRAWS)))
        L += ["", "### C2. M1 with at most two and at most four rounds (December 2 cells, 16 runs)", "",
              "| Run | Cap | Draw | Rounds used | Proposed / proved per round | RD | PC | Final proof starts |",
              "|---|---|---|---|---|---|---|---|"]
        M = {}
        for cap in ("cap 2", "cap 4"):
            for ins in ("add", "xori", "sw", "bge"):
                s1, c1, s2, c2 = M1_ROUNDS[cap][ins]
                for k, (stg, cid) in enumerate(((s1, c1), (s2, c2))):
                    rpath = os.path.join(self.b, stg, "reports", cid + ".json")
                    fpath = os.path.join(self.b, stg, "cells", cid, "fresh.json")
                    rep, fr = self.J(rpath), self.J(fpath)
                    rounds = rep["server"]["rounds"]
                    ru = self.add("C", "M1 %s" % cap, ins, "rounds used", k + 1, cid,
                                  str(sum(1 for r in rounds if r.get("helper"))), "fact", rpath, P("server", "rounds"),
                                  "len_with:helper", note="rounds that carry a helper batch")
                    per, proved = [], []
                    for i, r in enumerate(rounds):
                        h = r.get("helper")
                        if not h:
                            continue
                        a = self.add("C", "M1 %s" % cap, ins, "helper round %d proposed" % len(per + [0]), k + 1, cid,
                                     str(len(h["candidates"])), "fact", rpath,
                                     P("server", "rounds", i, "helper", "candidates"), "len")
                        n_ok = sum(1 for v in (h.get("proofs") or {}).values() if v.get("verdict") == "proved_local")
                        b = self.add("C", "M1 %s" % cap, ins, "helper round %d proved" % len(per + [0]), k + 1, cid,
                                     str(n_ok), "fact", rpath, P("server", "rounds", i, "helper", "proofs"),
                                     "count_eq:proved_local")
                        per.append("%s / %s" % (a, b))
                        proved.append(n_ok)
                    tv = []
                    for p in PROPS:
                        v = self._credit(fr["credit"][p])
                        tv.append(self.add("C", "M1 %s" % cap, ins, p.upper(), k + 1, cid, v, time_status(v), fpath,
                                           P("credit", p), "credit"))
                    f = fr["final"]
                    fv = whole(f["dispatch_offset"]) if f.get("launched") is True else "none (%s)" % f.get("reason")
                    fs = self.add("C", "M1 %s" % cap, ins, "final proof starts", k + 1, cid, fv, "final dispatch",
                                  fpath, P("final"), "final_start")
                    M[(cap, ins, k)] = {"rd": tv[0], "pc": tv[1], "rounds": ru, "proved": proved, "final": fs}
                    L.append("| %s | %s | %d | %s | %s | %s | %s | %s |" % (cid, cap, k + 1, ru, ", ".join(per), tv[0],
                                                                         tv[1], fs))
        self.C, self.M1 = C, M
        L += ["", "### How to read a value from the records (Table C)", "",
              "`N` = `all8-rerun-2026-12-07`; `B` = `boundary-rfram-2026-12-01` (read-only).", "",
              "- **C1 rounds and helpers**: `N/stage-3/tools-global/<q|k>/roots/<run>/client/cells/<a8q|a8k>-g-<run>/"
              "cell.json`, list `/ag/batches` (one entry per round: rounds used = its length); per round "
              "`/ag/batches/<i>/candidates` (proposed) and `/ag/batches/<i>/certified` (certified), counted within "
              "that one list. No number is summed across rounds or runs.",
              "- **C1 BH RD / PC**: same cell.json, `/pair/arms/bh/credited/<rd|pc>`: absent -> `%s`; stage `p0`, "
              "`retry`, `child-retry`, `ag<k>-retry` -> its `t`. Stage `final-shared`: the determination stamp, read "
              "as in Table A from `N/stage-3/global/<run>/stamps/<a8q|a8k>-g-<run>-final-shared.jsonl` (copied from the "
              "server) and `/branches/shared/final/dispatch_t` of the cell. The cell's own `t` for those is the call "
              "end, a few seconds later (add-31 PC 673.9 s, add-32 PC 824.9 s, xori-32 PC 863.7 s); the stage-3 "
              "listing `N/stage-3/checks/rq2-show-20261208.txt` shows the same whole seconds as the stamps." % DASH,
              "- **C1 BH final starts**: `/branches/<shared|bh>/final/dispatch_t` (branch `shared` for "
              "`identical_downstream`, `bh` for a fork unit; `none` = no BH final launched).",
              "- **C1 M3**: `N/stage-3/m2c/cells/<a8q|a8k>-m2c-<run>/audit.json`, `/recomputed/credit/<rd|pc>` "
              "(`credited` -> `offset_seconds`; earliest of prefix, learner and final, as in Table A); final start: "
              "`m2c.json` `/final/dispatch` in the same directory.",
              "- **C2 (M1)**: `B/<stage-i|stage-o|stage-w>/reports/<cell>.json`, `/server/rounds`: rounds with a "
              "`helper` entry are helper rounds; per such round, proposed = entries of `helper/candidates`, proved = "
              "entries of `helper/proofs` with `verdict` `proved_local`. RD / PC: `B/<stage>/cells/<cell>/fresh.json`, "
              "`/credit/<rd|pc>` (`credited` -> `offset_seconds`); final start: `/final/dispatch_offset` when "
              "`/final/launched` is true (`none (natural_completion_learning)` = both properties settled during "
              "learning).",
              "- Whole seconds, half up, from the stored value (the existing `rq5-m1-rounds.md` rounds the same "
              "stored values)."]
        self.md.append("\n".join(L))

    # ============================================================ Table D
    def run_dir(self, pattern, record_run_dir, what):
        """The copied run directory N/server-runs/<run> whose name matches `pattern`; the collected record's
        run_dir must end with the same name (only the last path component is compared)."""
        g = glob.glob(os.path.join(self.n, "server-runs", pattern))
        if len(g) != 1:
            raise BookError("%s: %d copied run directories match %s" % (what, len(g), pattern))
        if str(record_run_dir).rstrip("/").split("/")[-1] != os.path.basename(g[0]):
            raise BookError("%s: collected run_dir does not end with %s" % (what, os.path.basename(g[0])))
        return g[0]

    def ev_rows(self, epath, prop_upper):
        """(last property row, first cf_determined row) of an RD / PC target in an events.jsonl (line numbers)."""
        rows = self.J(epath)
        tg = TARGET[prop_upper.lower()]
        pr = [(ln, e) for ln, e in rows if e.get("event") == "property" and tg in str(e.get("property", ""))]
        de = [(ln, e) for ln, e in rows if e.get("event") == "cf_determined" and tg in str(e.get("property", ""))]
        if not pr:
            raise BookError("%s: no property event for %s" % (epath, prop_upper))
        return pr[-1], (de[0] if de else (None, None))

    @staticmethod
    def _mark(rows, mark, first=True):
        ms = [(ln, e) for ln, e in rows if e.get("event") == "cf_mark" and "index" not in e and e.get("mark") == mark]
        if not ms:
            return None, None
        return ms[0] if first else ms[-1]

    def table_d(self):
        path = os.path.join(self.n, "stage-5/checks/s5-results.json")
        aud = self.J(path)["audits"]
        if sorted(aud) != sorted(S5_ORDER):
            raise BookError("%s: runs %s differ from the expected 29" % (path, sorted(set(aud) ^ set(S5_ORDER))))
        L = ["## Table D. Replay without the model (stage 5, 29 runs)", "",
             "Session seconds from the session's start mark to the determination stamp (one decimal). "
             "Each helper of the set is first proved alone (60 s each), then RD and PC with the proved helpers "
             "assumed under the limit shown; `not proved in 300 s` refers to that final proof.", "",
             "| Run | Set (as stored) | Helpers given | RD | PC | Final limit (s) |", "|---|---|---|---|---|---|"]
        D = {}
        for rid in S5_ORDER:
            a = aud[rid]
            if a.get("valid") is not True:
                raise BookError("%s: %s not valid" % (path, rid))
            rdir = self.run_dir("*-stage5-s5-%s-*" % rid, a.get("run_dir"), rid)
            epath = os.path.join(rdir, "events.jsonl")
            rows = self.J(epath)
            ss = self._mark(rows, "script_start")
            vals = {}
            for P_ in ("RD", "PC"):
                (pl, pe), (dl, de) = self.ev_rows(epath, P_)
                r = a["result"][P_]
                ops = []
                if pe.get("status") == "proven":
                    if de is None or de.get("status") != "proven" or ss[0] is None:
                        raise BookError("%s %s: proven without a determination stamp" % (rid, P_))
                    exact = (decimal.Decimal(str(de["epoch_ms"])) - decimal.Decimal(str(ss[1]["epoch_ms"]))) / 1000
                    v = d1h(float(exact))
                    stored = float(r["session_s"])
                    if abs(float(exact) - stored) > 0.0051:
                        raise BookError("%s %s: events give %s, s5-results.json %s" % (rid, P_, exact, stored))
                    if d1(stored) != v:
                        self.rounding.append("replay %s %s: %s s (millisecond stamps), shown %s (rounded once); the "
                                             "stage tool stored %.2f, which would show %s" % (
                                                 rid, P_, exact, v, stored, d1(stored)))
                    ops = [(epath, "line:%d" % ss[0]), (epath, "line:%d" % dl)]
                else:
                    v = "not proved in 300 s"
                old = "not proved in 300 s" if r.get("proved") is not True else v
                if old != v:
                    raise BookError("%s %s: events give %s, s5-results.json %s" % (rid, P_, v, old))
                vals[P_] = self.add("D", "replay", "bge", P_, 1, rid, v,
                                    "proved" if v[0].isdigit() else "not proved in final limit",
                                    epath, "line:%d" % pl, "replay_ev:%s" % P_, ops,
                                    note="validity from %s /audits/%s/valid" % (self.rel(path), rid))
            ppath = os.path.join(self.n, "stage-5/runs/%s/plan.json" % rid)
            plan = self.J(ppath)
            if plan["final_limit_s"] != a["final_limit_s"] or \
                    [h["candidate_id"] for h in plan["helpers"]] != a["planned_helpers"]:
                raise BookError("%s: plan.json and s5-results.json disagree" % rid)
            lim = self.add("D", "replay", "bge", "final limit", 1, rid, str(int(plan["final_limit_s"])), "fact",
                           ppath, P("final_limit_s"), "int")
            hs = self.add("D", "replay", "bge", "helpers given", 1, rid,
                          ", ".join(h["candidate_id"] for h in plan["helpers"]), "fact", ppath, P("helpers"),
                          "join_key:candidate_id")
            D[rid] = vals
            L.append("| %s | %s | %s | %s | %s | %s |" % (rid, a.get("set"), ", ".join("`%s`" % h for h in
                                                                                     a["planned_helpers"]),
                                                       vals["RD"], vals["PC"], lim))
            del hs
        self.D = D
        L += ["", "### How to read a value from the records (Table D)", "",
              "`N` = `all8-rerun-2026-12-07`. Each run's directory was copied from the server to "
              "`N/server-runs/<run directory>` (`manifest.json`, `events.jsonl`); the run's plan to "
              "`N/stage-5/runs/<run>/plan.json`.", "",
              "- **RD / PC**: in the run's `events.jsonl`, the last `property` event whose `property` contains "
              "`o_rd_wdata_match` / `o_pc_wdata_match`: if its `status` is `proven`, the value is (`epoch_ms` of the "
              "first `cf_determined` event of that target − `epoch_ms` of the first `cf_mark` event with `mark` "
              "`script_start` and no `index`) / 1000, rounded once, half up, to one decimal (as in `rq5-replay.md`; "
              "the stage tool's `session_s`, stored to 0.01 s, is checked against it); otherwise `not proved in 300 "
              "s`. The index gives the "
              "three line numbers.",
              "- **Helpers given**: `plan.json` `/helpers`, the `candidate_id` of each entry in order; **final limit**: "
              "`/final_limit_s`. Set label: `N/stage-5/checks/s5-results.json` `/audits/<run>/set`.",
              "- Validity: `s5-results.json` `/audits/<run>/valid` (the stage's audit of width, rosters and helper "
              "order); every run is valid. The run directory is the one named in `/audits/<run>/run_dir` (the "
              "builder matches its last path component)."]
        self.md.append("\n".join(L))

    # ============================================================ Table E
    def bhs_run(self, d, T, ins):
        path = os.path.join(self.n, "stage-2/bhs/collect.json")
        rs = [r for r in self.J(path)["runs"] if r.get("draw") == d and r.get("cutoff") == T and r.get("case") == ins]
        valid = [r for r in rs if r.get("valid") is True]
        if len(valid) != 1:
            raise BookError("%s: %d valid BH-S runs for d%d T%d %s" % (path, len(valid), d, T, ins))
        if len(rs) != 1:
            self.internal.append("collect.json: d%d T%d %s has %d runs; the valid one (%s) is used" % (
                d, T, ins, len(rs), valid[0]["id"]))
        return path, valid[0]

    def session_start(self, mpath):
        """Session start of a BH-S run = manifest created_utc + queue_seconds (stage-2 protocol, as its tool)."""
        m = self.J(mpath)
        st = m["created_utc"].replace("Z", "").replace("+00:00", "")
        base, _, frac = st.partition(".")
        return calendar.timegm(time.strptime(base, "%Y-%m-%dT%H:%M:%S")) + (float("0." + frac) if frac else 0.0) \
            + float(m.get("queue_seconds") or 0.0)

    def bhs_session(self, run, p):
        """(session seconds at the determination stamp or None, operands) from the copied run directory."""
        rdir = self.run_dir("*-s2bhs-%s-*" % run["id"], run["run_dir"], run["id"])
        mpath, epath = os.path.join(rdir, "manifest.json"), os.path.join(rdir, "events.jsonl")
        (pl, pe), (dl, de) = self.ev_rows(epath, p.upper())
        if pe.get("status") != "proven":
            return None, [(epath, "line:%d" % pl), (mpath, "/")]
        if de is None or de.get("status") != "proven":
            raise BookError("%s %s: proven without a determination stamp" % (run["id"], p))
        return (float(de["epoch_ms"]) / 1000.0 - self.session_start(mpath),
                [(epath, "line:%d" % pl), (mpath, "/"), (epath, "line:%d" % dl)])

    def table_e(self):
        L = ["## Table E. Sharing, draws 22–24", "",
             "Seconds on the case clock; `%s` = not proved inside 1,800 s. One value per draw, `d22 / d23 / d24`." % DASH,
             "", "| Case | Prop. | BH alone | BH-S T = 450 | BH-S T = 600 | BH-S+ (C, T = 600) |",
             "|---|---|---|---|---|---|"]
        E = {}
        for ins in INS:
            for p in PROPS:
                cols = {c: [] for c in ("BH alone", "BH-S T = 450", "BH-S T = 600", "BH-S+ (C, T = 600)")}
                for j, d in enumerate(MAIN_DRAWS):
                    cols["BH alone"].append(self.v_bh("E", "BH alone", ins, p, j + 1, d))
                    b = self.bh_value(ins, d, p)
                    ppath = self.p2list(d)
                    bh = self.J(ppath)["bh_alone"][ins][p]
                    for T in (450, 600):
                        lst = self.J(self.p2list(d, T))["list"]
                        if self.J(self.p2list(d, T))["bh_alone"][ins][p] != bh:
                            raise BookError("d%d %s %s: bh_alone differs between the T450 and T600 lists" % (d, ins, p))
                        col = "BH-S T = %d" % T
                        if b["raw"] is not None and b["raw"] <= T:
                            v, ops = whole(b["raw"]), []
                            if (bh is None or bh > T) and not str(b["stage"]).startswith("cfinal"):
                                raise BookError("d%d %s %s: BH %s <= T but p2list %r" % (d, ins, p, b["raw"], bh))
                        else:
                            if ins not in lst:
                                raise BookError("d%d T%d: %s open after T but not in the list" % (d, T, ins))
                            cpath, run = self.bhs_run(d, T, ins)
                            r = run["result"][p.upper()]
                            sess, ops = self.bhs_session(run, p)
                            v = DASH if sess is None else whole(T + sess)
                            old = whole(T + r["session_s"]) if r.get("proved") is True else DASH
                            if old != v or (sess is not None and abs(sess - r["session_s"]) > 0.006):
                                raise BookError("%s %s: run directory gives %s (%r), collect.json %s" % (
                                    run["id"], p, v, sess, old))
                        cols[col].append(self.add("E", col, ins, p.upper(), j + 1, d, v, time_status(v), b["path"],
                                                  b["field"], "bhs2:%d:%s:%s" % (T, b["kind"], p), b["ops"] + ops,
                                                  note="own BH time if <= %d, else %d + session seconds" % (T, T)))
                    lst = self.J(ppath)["list"]
                    col = "BH-S+ (C, T = 600)"
                    ops = []
                    if b["raw"] is not None and b["raw"] <= 600:
                        v = whole(b["raw"])
                    else:
                        if ins not in lst:
                            raise BookError("d%d: %s open after 600 s but not in the BH-S+ list" % (d, ins))
                        cid = "s2c-d%d-%s" % (d, ins)
                        chk = self.J(os.path.join(self.n, "stage-2/checks/%s.json" % cid))
                        if chk.get("valid") is not True:
                            raise BookError("%s not valid" % cid)
                        cpath = os.path.join(self.n, "stage-2/p2/cells/%s/cell.json" % cid)
                        cc = self.J(cpath)["credits"].get(p) or {}
                        v = whole(cc["case_s"]) if cc.get("credited") is True else DASH
                        ops = [(cpath, P("credits"))]
                    cols[col].append(self.add("E", col, ins, p.upper(), j + 1, d, v, time_status(v), b["path"],
                                              b["field"], "bhsplus2:%s:%s" % (b["kind"], p), b["ops"] + ops,
                                              note="own BH time if <= 600, else the cell's credits.%s.case_s" % p))
                E[(ins, p)] = cols
                L.append("| %s | %s | %s |" % (ins.upper(), p.upper(), " | ".join(" / ".join(v) for v in cols.values())))
        L += ["", "**Pool size per draw and T** (helpers in the shared pool)", "", "| Draw | T = 450 | T = 600 |",
              "|---|---|---|"]
        for d in MAIN_DRAWS:
            cells = []
            for T in (450, 600):
                path = self.p2list(d, T)
                cells.append(self.add("E", "pool size T = %d" % T, "", "pool size", MAIN_DRAWS.index(d) + 1, d,
                                      str(int(self.J(path)["pool_size"])), "fact", path, P("pool_size"), "int"))
            L.append("| %d | %s | %s |" % (d, cells[0], cells[1]))
        L += ["", "**Pool re-proof seconds per BH-S session** (`pool_phase_s`; `not run` = the instruction was not "
              "in that draw's list: both properties determined by its own BH cell by second T)", "",
              "| Case | d22 T = 450 | d22 T = 600 | d23 T = 450 | d23 T = 600 | d24 T = 450 | d24 T = 600 |",
              "|---|---|---|---|---|---|---|"]
        for ins in INS:
            cells = []
            for d in MAIN_DRAWS:
                for T in (450, 600):
                    if ins not in self.J(self.p2list(d, T))["list"]:
                        cells.append("not run")
                        continue
                    cpath, run = self.bhs_run(d, T, ins)
                    rdir = self.run_dir("*-s2bhs-%s-*" % run["id"], run["run_dir"], run["id"])
                    mpath, epath = os.path.join(rdir, "manifest.json"), os.path.join(rdir, "events.jsonl")
                    ln, mk = self._mark(self.J(epath), "prove_start", first=False)
                    if ln is None:
                        raise BookError("%s: no prove_start mark" % epath)
                    raw = float(mk["epoch_ms"]) / 1000.0 - self.session_start(mpath)
                    v = d1h(raw)
                    if abs(raw - float(run["pool_phase_s"])) > 0.0051:
                        raise BookError("%s: pool phase %.4f from the run, %s in collect.json" % (run["id"], raw,
                                                                                                 run["pool_phase_s"]))
                    if d1(run["pool_phase_s"]) != v:
                        self.rounding.append("pool re-proof %s: %.4f s, shown %s (rounded once); collect.json stores "
                                             "%.2f, which would show %s" % (run["id"], raw, v,
                                                                            float(run["pool_phase_s"]),
                                                                            d1(run["pool_phase_s"])))
                    cells.append(self.add("E", "pool re-proof T = %d" % T, ins, "pool_phase_s",
                                          MAIN_DRAWS.index(d) + 1, d, v, "fact", mpath, "/", "pool_phase",
                                          [(epath, "line:%d" % ln)]))
            L.append("| %s | %s |" % (ins.upper(), " | ".join(cells)))
        self.E = E
        L += ["", "### How to read a value from the records (Table E)", "",
              "`N` = `all8-rerun-2026-12-07`. Credit rule: `N/stage-2/PROTOCOL.md`, section Credit.", "",
              "- **BH alone**: as Table A, BH column (same records, same rule).",
              "- **BH-S at T** (T = 450, 600): let b = the BH-alone time of the same instruction, property and draw, "
              "read as in Table A (unrounded; the index row cites its record first). If b <= T: the value is b. "
              "Otherwise the BH-S session `S-d<d>-T<T>-<case>`, whose run directory was copied from the server to "
              "`N/server-runs/<run directory>` (the one named in `N/stage-2/bhs/collect.json` `/runs/[id=...]/run_dir`, "
              "matched by its last path component; that record also gives validity): in its `events.jsonl`, the last "
              "`property` event of the target decides proved (`status` `proven`) or not (`%s`); if proved, the value "
              "is T + (`epoch_ms` of the first `cf_determined` event of the target / 1000 − session start), session "
              "start = `manifest.json` `created_utc` (as seconds since the epoch, UTC) + `queue_seconds`; `%s` if "
              "above 1,800. Example: d22 ADD PC, b = 1,257.901 > 600, session seconds 74.16 -> 674.16 -> 674. The "
              "builder checks the value against `collect.json` `/result/<RD|PC>/session_s` (stored to 0.01 s)."
              % (DASH, DASH),
              "- **BH-S+ (schedule C, T = 600)**: if b <= 600 the value is b. Otherwise "
              "`N/stage-2/p2/cells/s2c-d<d>-<case>/cell.json`, `/credits/<rd|pc>`: `credited` true -> `case_s` "
              "(stored = 600 + `session_s` of the earliest determination of any track); absent or not credited -> "
              "`%s`. The cell is used only if `N/stage-2/checks/s2c-d<d>-<case>.json` has `valid` true." % DASH,
              "- **Pool size**: `/pool_size` of `d<d>-p2list.json` (T = 600) and `d<d>-p2list-T450.json` (T = 450); "
              "the member list is `/d<d>-T600/pool` (or `-T450`) of `d<d>-pools.json` / `d<d>-pools-T450.json`.",
              "- **Pool re-proof seconds**: in the session's copied run directory, `epoch_ms` / 1000 of the last "
              "`cf_mark` event with `mark` `prove_start` and no `index` (`events.jsonl`) − session start (as above), "
              "rounded once, half up, to one decimal (the stage tool's `collect.json` `/pool_phase_s`, stored to "
              "0.01 s, is checked against it)."]
        self.md.append("\n".join(L))

    # ============================================================ Table F
    def _call_out(self, cdir, name):
        files = [f for f in glob.glob(os.path.join(cdir, "calls", "*-%s.out" % name))
                 if os.path.basename(f).split("-", 1)[1] == name + ".out"]
        if len(files) > 1:
            raise BookError("%s: %d outputs for %s" % (cdir, len(files), name))
        return files[0] if files else None

    def table_f(self):
        L = ["## Table F. Per-unit facts, draws 22–24 (27 BH / M3 units)", "",
             "### F1. Units", "",
             "| Unit | Route (`pair.classification`) | Fork at (s) | M3 contract session (s) |", "|---|---|---|---|"]
        helpers = []
        for d in MAIN_DRAWS:
            for ins in INS:
                unit = "%s-%d" % (ins, d)
                cdir = self.s1_cell(ins, d)
                cpath = os.path.join(cdir, "cell.json")
                cell = self.J(cpath)
                pair = cell["pair"]
                route = self.add("F", "unit", ins, "route", MAIN_DRAWS.index(d) + 1, d, pair["classification"],
                                 "fact", cpath, P("pair", "classification"), "str")
                fork = ""
                if pair["classification"] == "paired_conditional":
                    fork = self.add("F", "unit", ins, "fork at", MAIN_DRAWS.index(d) + 1, d, d1(pair["fork_t"]),
                                    "fact", cpath, P("pair", "fork_t"), "dec1")
                rpath = os.path.join(self.n, "stage-1/con/runs/a8-c-%s-%d/result.json" % (ins, d))
                con = self.add("F", "unit", ins, "M3 contract session", MAIN_DRAWS.index(d) + 1, d,
                               whole(self.J(rpath)["timing"]["elapsed_seconds"]), "fact", rpath,
                               P("timing", "elapsed_seconds"), "sec")
                L.append("| %s | %s | %s | %s |" % (unit, route, fork or "", con))
                for bname, prefix, rnd in (("batch1", "", 1), ("child", "child-", 2)):
                    b = cell["b2"].get(bname)
                    if not b:
                        continue
                    for cid in b["candidates"]:
                        dv = b["direct"][cid]
                        fate = self.add("F", "helper", ins, "fate %s" % cid, MAIN_DRAWS.index(d) + 1, d,
                                        {"proved_global": "proved", "pending_global": "still unproved at 60 s",
                                         "refuted_global": "refuted", None: "rejected before proof"}[dv], "fact",
                                        cpath, P("b2", bname, "direct", cid), "fate")
                        js = wall = gate = ""
                        if dv is not None:
                            key = "%sh-proof-%s" % (prefix, cid)
                            out = self._call_out(cdir, key)
                            js = self.add("F", "helper", ins, "Jasper s %s" % cid, MAIN_DRAWS.index(d) + 1, d,
                                          d2(self.J(out)["native_events"][0]["time"]), "fact", out,
                                          P("native_events", 0, "time"), "dec2")
                            wall = self.add("F", "helper", ins, "call wall s %s" % cid, MAIN_DRAWS.index(d) + 1, d,
                                            d1(cell["stages"][key]["call"]["elapsed_seconds_including_queue"]), "fact",
                                            cpath, P("stages", key, "call", "elapsed_seconds_including_queue"), "dec1")
                        else:
                            gout = self._call_out(cdir, "%sgate" % prefix)
                            g = [c for c in self.J(gout)["admission"]["candidates"] if c.get("id") == cid]
                            if len(g) != 1:
                                raise BookError("%s: gate record for %s not found" % (gout, cid))
                            gate = "%s: %s" % (g[0].get("verdict"), self.add(
                                "F", "helper", ins, "gate reason %s" % cid, MAIN_DRAWS.index(d) + 1, d,
                                g[0].get("reason"), "fact", gout, P("admission", "candidates", "[id=%s]" % cid, "reason"),
                                "str"))
                        helpers.append("| %s | %d | `%s` | %s | %s | %s | %s |" % (unit, rnd, cid, fate, js, wall, gate))
        L += ["", "### F2. Every helper proposed in the global helper loop (shared by BH and M2)", "",
              "Jasper s = Jasper's own reported proof time of the helper's 60 s direct proof on the full design; "
              "call wall = the call's wall time including the queue.", "",
              "| Unit | Round | Helper | Fate | Jasper s | Call wall s | Gate record (rejected only) |",
              "|---|---|---|---|---|---|---|"] + helpers
        # F3 helper source (rq6-helper-source rows)
        import paper_tables as pt  # the classification rules (regex) only; nothing is computed from its tables
        L += ["", "### F3. Pool helpers (T = 600) whose expression equates the monitored PC with the fetch address",
              "", "Rows of `rq6-helper-source.md` (rule: the expression contains `<...>debug.pc == <...>ctrl.o_ibus_adr`"
              ", either order, whole signals). Certified at = the second stored after `@` in the pool entry.", "",
              "| Draw | Helper | Contributed by | Certified at (s) | Pool entry |", "|---|---|---|---|---|"]
        for d in MAIN_DRAWS:
            ppath = os.path.join(self.n, "stage-2/pools/d%d-pools.json" % d)
            hpath = os.path.join(self.n, "stage-2/pools/d%d-helpers.json" % d)
            expr = {"%s/%s" % (h["case"], h["candidate_id"]): h["expression"] for h in self.J(hpath)["helpers"]}
            for i, e in enumerate(self.J(ppath)["d%d-T600" % d]["pool"]):
                m = re.match(r"^([a-z]+)/(h_[A-Za-z0-9_]+)@([0-9.]+)$", e)
                if not pt.states_pc_fetch(expr["%s/%s" % (m.group(1), m.group(2))]):
                    continue
                t = self.add("F", "pool helper PC = fetch address", m.group(1), "certified at %s" % m.group(2),
                             MAIN_DRAWS.index(d) + 1, d, d1(m.group(3)), "fact", ppath, P("d%d-T600" % d, "pool", i),
                             "pool_t", note="expression in %s" % self.rel(hpath))
                L.append("| %d | `%s` | %s | %s | `%s` |" % (d, m.group(2), m.group(1).upper(), t, e))
        L += ["", "No pool helper at T = 600 in draws 22–24 states PC alignment, and no BGE candidate stating alignment "
              "was proposed before T = 600 under BH alone (the other two parts of `rq6-helper-source.md`; nothing to "
              "list)."]
        # F4 CTI rows
        L += ["", "### F4. BGE, what the model was shown and what it answered, per helper round (rows of "
              "`rq6-cti-alignment.md`)", "",
              "PC[1:0] = the two low bits of `%s` in frame 0 of the request's counterexample to induction." % PC_SIGNAL,
              "", "| Part | Draw | Round | Cell directory | PC[1:0] | Candidates answered | Candidates stating "
              "alignment (verdict of their own proof) |", "|---|---|---|---|---|---|---|"]
        parts = [("a: BH alone", d, (os.path.join(self.n, "stage-3/tools-global/q/roots/bge-%d/client/cells/"
                                                       "a8q-g-bge-%d" % (d, d)) if d >= 31 else self.s1_cell("bge", d)))
                 for d in CTI_A]
        parts += [("b: BH-S+", d, os.path.join(self.n, "stage-2/p2/cells/s2c-d%d-bge" % d)) for d in MAIN_DRAWS]
        for part, d, cdir in parts:
            k = 1
            while True:
                nm = "h" if k == 1 else "h%d" % k
                rq = os.path.join(cdir, nm + "-request.json")
                if not os.path.isfile(rq):
                    break
                frames = self.J(rq)["context"]["trace"]["frames"]
                low = self.add("F", "CTI %s" % part, "bge", "round %d PC[1:0]" % k, k, d,
                               frames[0]["dut_internal"][PC_SIGNAL][-2:], "fact", rq,
                               P("context", "trace", "frames", 0, "dut_internal", PC_SIGNAL), "low2")
                rs = os.path.join(cdir, nm + "-response.json")
                if os.path.isfile(rs):
                    cands = self.J(rs).get("candidates")
                    ans = self.add("F", "CTI %s" % part, "bge", "round %d candidates" % k, k, d, str(len(cands or [])),
                                   "fact", rs, P("candidates"), "len")
                    al = []
                    for c in cands or []:
                        if not pt.states_alignment(c.get("expression") or ""):
                            continue
                        out = self._call_out(cdir, "%sh-proof-%s" % (pt._round_prefix(k), c["id"]))
                        if out is None:
                            raise BookError("%s: no helper-proof output for %s" % (cdir, c["id"]))
                        v = self.add("F", "CTI %s" % part, "bge", "round %d %s verdict" % (k, c["id"]), k, d,
                                     {"proved_global": "certified", "refuted_global": "refuted",
                                      "pending_global": "pending"}[self.J(out)["verdict"]], "fact", out, P("verdict"),
                                     "verdict")
                        al.append("`%s` (%s)" % (c["id"], v))
                    alt = ", ".join(al) or "none"
                else:
                    ans, alt = "no response file", ""
                L.append("| %s | %d | %d | `%s` | %s | %s | %s |" % (part, d, k, self.rel(cdir), low, ans, alt))
                k += 1
        L += ["", "### How to read a value from the records (Table F)", "",
              "`N` = `all8-rerun-2026-12-07`; unit cell = `N/stage-1/tools-global/roots/<case>-<d>/client/cells/"
              "a8-g-<case>-<d>/`.", "",
              "- **Route**: `cell.json` `/pair/classification` (`paired_conditional` = the unit took M2's inner "
              "decomposition after a helper stayed unproved at 60 s; fork second `/pair/fork_t`).",
              "- **M3 contract session**: `N/stage-1/con/runs/a8-c-<case>-<d>/result.json`, `/timing/elapsed_seconds` "
              "(start of the contract learner's first step to the end of its last step), whole seconds half up.",
              "- **Helpers**: `cell.json` `/b2/batch1/candidates` (round 1) and `/b2/child/candidates` (round 2); "
              "fate = `/b2/<batch1|child>/direct/<helper>`: `proved_global` -> proved, `pending_global` -> still "
              "unproved at 60 s, `refuted_global` -> refuted, `null` -> rejected before proof (reason: the round's "
              "gate output `calls/*-gate.out` or `*-child-gate.out`, `/admission/candidates/[id=<helper>]/reason`).",
              "- **Jasper s**: `calls/NNN-h-proof-<helper>.out` (round 2: `NNN-child-h-proof-<helper>.out`), the JSON "
              "object after the first `{`, `/native_events/0/time` (one event per file), two decimals. **Call wall "
              "s**: `cell.json` `/stages/<h-proof-<helper>|child-h-proof-<helper>>/call/"
              "elapsed_seconds_including_queue`, one decimal.",
              "- **F3**: `N/stage-2/pools/d<d>-pools.json`, `/d<d>-T600/pool/<i>` (text `case/helper@seconds`); the "
              "expression is in `d<d>-helpers.json`. **F4**: in the cell directory shown, `h-request.json` (round 1) "
              "or `h<k>-request.json`, `/context/trace/frames/0/dut_internal/%s`, last two characters; answered = "
              "entries of `/candidates` in `h[<k>]-response.json`; verdict = `calls/*-<prefix>h-proof-<helper>.out` "
              "`/verdict` (prefix none / `child-` / `ag<k>-` for round 1 / 2 / k; `proved_global` -> certified, "
              "`refuted_global` -> refuted). \"Stating alignment\" is the expression rule of `rq6-pool-cost.md` "
              "(two low bits of a `pc` / `adr` signal constrained), a reading of the text, not a stored field." % PC_SIGNAL]
        self.md.append("\n".join(L))

    # ============================================================ build
    def build(self):
        self.table_a()
        self.table_b()
        self.table_c()
        self.table_d()
        self.table_e()
        self.table_f()
        return self


# ================================================================ cross-check against the existing tables

def _cells(line):
    return [c.strip() for c in line.strip().strip("|").split("|")]


def _norm(v):
    v = v.replace("**", "").replace("‡", "").replace("§", "").replace("¶", "").strip()
    return "false cex" if v == "false" else v


def _triple(s):
    return [_norm(x) for x in s.split(" / ")]


def crosscheck(book, tables_dir, compared=None):
    """Differences between the raw book and the existing generated tables (strings; nothing is changed).

    `compared`, if a dict, receives per existing table the number of cells compared (used by the tests to make
    sure the parse did not silently skip a table)."""
    diffs = []
    seen = compared if compared is not None else {}

    def tick(name):
        seen[name] = seen.get(name, 0) + 1

    def rd(name):
        with open(os.path.join(tables_dir, name)) as f:
            return f.read()
    # Table A against rq1-table1.md
    cols = ["B0", "BC", "M1", "BH", "M3"]
    for line in rd("rq1-table1.md").splitlines():
        c = _cells(line)
        if len(c) == 7 and c[0].lower() in INS and c[1] in ("RD", "PC"):
            for k, col in enumerate(cols):
                old, new = _triple(c[2 + k]), book.A[(col, c[0].lower(), c[1].lower())]
                tick("rq1-table1.md")
                for j in range(3):
                    if old[j] != new[j]:
                        diffs.append("rq1-table1.md %s %s %s draw %d: table %s, records %s" % (
                            col, c[0], c[1], j + 1, old[j], new[j]))
    # Table E against rq4-draws-22-24.md
    names = ["BH alone", "BH-S T = 450", "BH-S T = 600", "BH-S+ (C, T = 600)"]
    for line in rd("rq4-draws-22-24.md").splitlines():
        c = _cells(line)
        if len(c) == 6 and c[0].lower() in INS and c[1] in ("RD", "PC"):
            for k, col in enumerate(names):
                old, new = _triple(c[2 + k]), book.E[(c[0].lower(), c[1].lower())][col]
                tick("rq4-draws-22-24.md")
                for j in range(3):
                    if old[j] != new[j]:
                        diffs.append("rq4-draws-22-24.md %s %s %s draw %d: table %s, records %s" % (
                            col, c[0], c[1], j + 1, old[j], new[j]))
    # Table B against rq4-cut.md
    cur = None
    for line in rd("rq4-cut.md").splitlines():
        c = _cells(line)
        if len(c) != 8 or c[1] not in ("RD", "PC", "Contract complete at"):
            continue
        if c[0]:
            cur = c[0].lower()
        if cur not in INS:
            continue
        for k, (col, cond) in enumerate((("BC", "cut1"), ("BC", "scratch"), ("BC", "given"), ("M1", "cut1"),
                                         ("M1", "scratch"), ("M1", "given"))):
            old = c[2 + k]
            tick("rq4-cut.md")
            if c[1] in ("RD", "PC"):
                p = c[1].lower()
                new = " / ".join(book.A[(col, cur, p)]) if cond == "cut1" else book.B[(col, cond, cur, p)]
                if _triple(old) != _triple(new):
                    diffs.append("rq4-cut.md %s %s %s %s: table %s, records %s" % (col, cond, cur.upper(), c[1], old, new))
            else:
                if cond == "cut1":
                    new = book.B[(col, "cut1", cur, "contract")]
                    if _triple(old) != _triple(new):
                        diffs.append("rq4-cut.md %s Cut 1 %s contract: table %s, records %s" % (col, cur.upper(), old,
                                                                                               new))
                    continue
                new = book.B[(col, cond, cur, "contract")]
                if old.startswith("not complete"):
                    m = re.search(r"final from ([\d,]+)", old)
                    fin = book.B[(col, cond, cur, "final")]
                    if not new.startswith("not complete") or not m or m.group(1) != fin:
                        diffs.append("rq4-cut.md %s %s %s contract: table %s, records %s (final starts %s)" % (
                            col, cond, cur.upper(), old, new, fin))
                    m = re.search(r"\((\d+) rounds", old)
                    if cond == "scratch" and (not m or m.group(1) != book.B[(col, cond, cur, "rounds")]):
                        diffs.append("rq4-cut.md %s %s %s contract rounds: table %s, records %s" % (
                            col, cond, cur.upper(), old, book.B[(col, cond, cur, "rounds")]))
                elif old != new:
                    diffs.append("rq4-cut.md %s %s %s contract: table %s, records %s" % (col, cond, cur.upper(), old,
                                                                                         new))
    # Table C against rq2-cap4.md and rq5-m1-rounds.md
    for line in rd("rq2-cap4.md").splitlines():
        c = _cells(line)
        if len(c) != 10 or not re.match(r"^[a-z]+-\d+", c[0]):
            continue
        unit = c[0].split()[0]
        u = book.C[unit]
        tick("rq2-cap4.md")
        old_cert = re.search(r"\(([\d, ]+)\)", c[2]).group(1)
        if old_cert != ", ".join(str(x) for x in u["certified"]):
            diffs.append("rq2-cap4.md %s certified per round: table %s, records %s" % (unit, old_cert, u["certified"]))
        for k, (who, vals) in enumerate((("BH", u["bh"]), ("M3", u["m3"]))):
            old = [x.strip() for x in c[4 + k].split(" / ")]
            for p, o, n in zip(("RD", "PC"), old, vals):
                if o != n and not (o == "n/a" and n == DASH):
                    diffs.append("rq2-cap4.md %s %s %s: table %s, records %s" % (unit, who, p, o, n))
        if c[6] != u["m3_final"]:
            diffs.append("rq2-cap4.md %s M3 final dispatch: table %s, records %s" % (unit, c[6], u["m3_final"]))
    cur = None
    for line in rd("rq5-m1-rounds.md").splitlines():
        c = _cells(line)
        if len(c) != 4 or c[1] in ("Row", ""):
            continue
        if c[0]:
            cur = c[0].lower()
        if cur not in ("add", "xori", "sw", "bge"):
            continue
        for cap, cell in (("cap 2", c[2]), ("cap 4", c[3])):
            old = [x.strip() for x in cell.split(" / ")]
            for k in range(2):
                m = book.M1[(cap, cur, k)]
                tick("rq5-m1-rounds.md")
                if c[1] in ("RD", "PC"):
                    new = m[c[1].lower()]
                elif c[1] == "Rounds taken":
                    new = m["rounds"]
                elif c[1] == "Helpers proved":
                    new = str(sum(m["proved"]))  # test-side sum, only to compare with the existing table
                else:
                    new = m["final"]
                    if new.startswith("none (natural"):
                        new = "none (both settled in learning)"
                if old[k] != new:
                    diffs.append("rq5-m1-rounds.md M1 %s %s %s draw %d: table %s, records %s" % (
                        cap, cur.upper(), c[1], k + 1, old[k], new))
    # Table D against rq5-replay.md
    text = rd("rq5-replay.md")
    for line in text.splitlines():
        c = _cells(line)
        if len(c) == 4 and c[0] in book.D:
            tick("rq5-replay.md")
            for P_, o in zip(("RD", "PC"), c[2:4]):
                if o != book.D[c[0]][P_]:
                    diffs.append("rq5-replay.md %s %s: table %s, records %s" % (c[0], P_, o, book.D[c[0]][P_]))
        if len(c) == 5 and re.match(r"^bge-\d+$", c[0]):
            u = int(c[0].split("-")[1])
            pre = "A" if u >= 31 else "D"
            tick("rq5-replay.md")
            for rid, cell in (("%s-%d-own" % (pre, u), c[2]), ("%s-%d-align" % (pre, u), c[3]), ("E-%d" % u, c[4])):
                o = [x.strip() for x in cell.split(" / ")]
                for P_, ov in zip(("RD", "PC"), o):
                    if ov != book.D[rid][P_]:
                        diffs.append("rq5-replay.md %s %s: table %s, records %s" % (rid, P_, ov, book.D[rid][P_]))
    return diffs


# ================================================================ output

def write_csv(rows):
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=CSV_FIELDS, lineterminator="\n")
    w.writeheader()
    for r in rows:
        w.writerow(r)
    return buf.getvalue()


def render(book, stamp, n_checked, diffs, layout="local"):
    derived = sum(1 for r in book.rows if r["source"] == "derived-file")
    head = ["# Raw-data book: SERV experiments, every stored value", "",
            "Generated by `%s` at %s (from `date`). One value per run, each "
            "with the record it is read from; nothing here is counted across runs, summed, averaged or turned into "
            "a share. Machine-readable index: `raw-index.csv` (one row per value shown: file, field, formula id, "
            "operands); every row was re-read from its record by the independent reader `tools/raw_verify.py` before "
            "this file was written (%d rows re-read, 0 differences)." % (
                "report-all8-2026-12-07/tools/raw_book.py" if layout == "local"
                else "report/all8-rerun-2026-12-07/tools/raw_book.py", stamp, n_checked), "",
            "Conventions: seconds on the 1,800 s case clock unless a table says otherwise; whole seconds are the "
            "stored value rounded half up (`int(x + 0.5)`), as in the existing tables; `%s` = not proved inside "
            "1,800 s; paths are relative to the records root (the directory that holds `all8-rerun-2026-12-07/` and "
            "`boundary-rfram-2026-12-01/`%s); `N` = `all8-rerun-2026-12-07`. Every row cites the run's own record. "
            "Records that were kept on the server during the study were copied to `N` (manifest: "
            "`N/server-originals-20261210/MANIFEST.tsv`, with SHA-256): B0 `b0.json` files (`N/stage-4/b0-1800-d<d>/`), "
            "final-proof stamp files (`N/stage-1/global/`, `N/stage-3/global/`), stage-5 plans (`N/stage-5/runs/`) "
            "and the BH-S and stage-5 run directories (`manifest.json`, `events.jsonl`; `N/server-runs/`)." % (
                DASH, "" if layout == "local" else ": `experiments/` in the repository"), ""]
    tail = ["## Records that disagree with each other or with an existing table", "",
            "The raw book shows the original record's value. Where a run's own record (`fresh.json`, `b0.json`) and "
            "the stage-4 check record differ by one whole second, the check record stores the value already rounded "
            "to 0.1 s (e.g. 589.484 -> 589.5); rounding that again gives 590, rounding the original once gives 589. "
            "The generated tables (`make_tables.py`) round the original once, like this book; the check records "
            "themselves are unchanged.", ""]
    if not diffs and not book.internal:
        tail.append("None found.")
    for d in book.internal:
        tail.append("- record vs record: %s" % d)
    for d in diffs:
        tail.append("- existing table vs records: %s" % d)
    tail += ["", "## Check-record values with a tenth of 5, settled from the run's own record", ""]
    tail += ["- %s" % a for a in book.settled] or ["None."]
    tail += ["", "## Conditional finals credited at their verdict stamp", "",
             "Report rule: a property credited in a conditional final (`cfinal-bh`, `cfinal-m2`) is credited at its "
             "verdict stamp on the case clock, as the stage-2 protocol does for every other final; the stage tools "
             "stored the call end for these calls. The values above use the stamp; the records are unchanged."]
    tail += [""] + (["- %s" % a[1] for a in book.cfinal] or ["None."])
    tail += ["", "## One-decimal values rounded once from the originals", "",
             "Shown rounded once, half up, from the unrounded seconds of the run's own record, as in the generated "
             "tables. The stage tool stored these values rounded to 0.01 s; where rounding that stored value again "
             "would give a different digit, it is listed here."]
    tail += [""] + (["- %s" % a for a in book.rounding] or ["None."])
    tail += ["", "## Values whose shown value cannot be settled from the records", ""]
    tail += ["- %s" % a for a in book.ambiguous] or ["None."]
    del derived
    return "\n".join(head) + "\n" + "\n\n".join(book.md) + "\n\n" + "\n".join(tail) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", default=default_root(HERE), help="records root (holds all8-rerun-2026-12-07/)")
    ap.add_argument("--out", default=os.path.join(os.path.dirname(HERE), "raw"))
    ap.add_argument("--tables", default=os.path.join(os.path.dirname(HERE), "tables"),
                    help="generated tables the book is cross-checked against (a check, not content)")
    ap.add_argument("--layout", choices=("local", "repo"), default="local")
    ap.add_argument("--copy-to", default=None, help="also copy RAW-DATA.md and raw-index.csv here")
    ap.add_argument("--stamp", required=True, help="timestamp text from `date`, passed in by the caller")
    a = ap.parse_args(argv)
    try:
        book = Book(a.root).build()
    except BookError as e:
        sys.stderr.write("raw_book: REFUSED: %s\n" % e)
        return 2
    rows = list(csv.DictReader(io.StringIO(write_csv(book.rows))))
    n, bad = raw_verify.verify_rows(rows, a.root)
    if bad or n != len(book.rows):
        for b in bad:
            sys.stderr.write("raw_book: ROUND TRIP: %s\n" % b)
        sys.stderr.write("raw_book: REFUSED: %d of %d rows differ on re-reading\n" % (len(bad), len(book.rows)))
        return 2
    diffs = crosscheck(book, a.tables)
    md = render(book, a.stamp, n, diffs, a.layout)
    os.makedirs(a.out, exist_ok=True)
    with open(os.path.join(a.out, "RAW-DATA.md"), "w") as f:
        f.write(md)
    with open(os.path.join(a.out, "raw-index.csv"), "w", newline="") as f:
        f.write(write_csv(book.rows))
    if a.copy_to:
        os.makedirs(a.copy_to, exist_ok=True)
        for name in ("RAW-DATA.md", "raw-index.csv"):
            shutil.copyfile(os.path.join(a.out, name), os.path.join(a.copy_to, name))
    print("rows %d; re-read %d; derived-file %d; record-vs-record %d; table differences %d" % (
        len(book.rows), n, sum(r["source"] == "derived-file" for r in book.rows), len(book.internal), len(diffs)))
    for d in book.internal:
        print("internal:", d)
    for d in diffs:
        print("diff:", d)
    return 0


if __name__ == "__main__":
    sys.exit(main())
