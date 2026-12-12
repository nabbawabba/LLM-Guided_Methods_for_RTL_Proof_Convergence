#!/usr/bin/env python3
"""Paper data: the values the course paper reports, as readable tables with links to the records (stdlib only).

Reads only raw/raw-index.csv (one row per stored value, written by raw_book.py) and writes into --out (default:
report/paper-data/ of the repository)

    main-comparison.md, m3-contract-session.md, helper-fates.md, rq4-two-cuts.md, rq5-helper-rounds.md,
    rq5-replay.md, rq6-sharing.md, rq6-pool-helpers-and-cti.md
    paper-index.csv   the selected index rows, first column paper_file, record paths relative to the repository

Every selection count is checked against the expected count, every expected row must be present exactly once, and
every record path written (index column file, paths in operands and note, every link target) must exist under the
repository root; otherwise nothing is written (exit 2). Other files in --out are left alone.

    python3 -I report/all8-rerun-2026-12-07/tools/paper_data.py --stamp "$(date)" [--index PATH] [--out DIR]
        [--repo ROOT]
"""

import argparse
import csv
import decimal
import io
import os
import re
import sys

DASH = "—"
INS = ["add", "xori", "srai", "jalr", "sw", "bge", "andi", "sb", "slt"]
PROPS = ["RD", "PC"]
REPO_PREFIX = "experiments/"
TOPS = ("all8-rerun-2026-12-07/", "boundary-rfram-2026-12-01/")
E = "experiments/all8-rerun-2026-12-07"
X = "experiments/boundary-rfram-2026-12-01/stage-x"
GENERATOR = "report/all8-rerun-2026-12-07/tools/paper_data.py"
SOURCE = "report/all8-rerun-2026-12-07/raw/raw-index.csv"

FILES = ["main-comparison.md", "m3-contract-session.md", "helper-fates.md", "rq4-two-cuts.md",
         "rq5-helper-rounds.md", "rq5-replay.md", "rq6-sharing.md", "rq6-pool-helpers-and-cti.md"]
INDEX_FILE = "paper-index.csv"

C_COLS = ("BH/M3 cap 4", "BH cap 4", "M3 cap 4")
E_COLS = ("BH alone", "BH-S T = 600", "BH-S+ (C, T = 600)", "pool size T = 600", "pool re-proof T = 600")
F8_COLS = ("pool helper PC = fetch address", "CTI a: BH alone", "CTI b: BH-S+")
REPLAY_RUNS = (["B-35-all"] + ["B-35-wo%d" % k for k in range(1, 7)] + ["C-35-nec"]
               + ["A-%d-own" % d for d in (31, 32, 33, 34)] + ["D-%d-own" % d for d in (22, 23, 24)]
               + ["E-%d" % d for d in (31, 32, 33, 34)] + ["E-%d" % d for d in (22, 23, 24)])
C_RUNS = ["add-31", "xori-31", "sw-31", "bge-31", "jalr-31", "add-32", "xori-32", "sw-32", "bge-32", "jalr-32",
          "bge-33", "bge-34", "bge-35"]
LEARN_RUNS = (("add", "rx-bc-add-rcasf-n10-1"), ("bge", "rx-bc-bge-rcasf-n10-1"))
REPEAT_CASES = {"add", "xori", "srai", "jalr"}  # BC third value = registered technical repeat, draw 53

# Rows per item, established from the index of December 10 plus the 16 contract-round rows of Table B.
EXPECTED = {1: 324, 2: 57, 3: 250, 4: 190, 5: 155, 6: 88, 7: 186, 8: 56}
# Properties proved inside 1,800 s, summed over the three draws (of 54); M2 is reported, not checked.
EXPECTED_PROVED = {"B0": 29, "BC": 32, "M1": 42, "BH": 43, "M3": 41}

_PREFIX_RE = re.compile(r"(?<![\w./-])((?:all8-rerun-2026-12-07|boundary-rfram-2026-12-01)/)")
_PATH_RE = re.compile(r"(?<![\w./-])experiments/(?:all8-rerun-2026-12-07|boundary-rfram-2026-12-01)/[^\s#|,;()`]+")


class PaperDataError(Exception):
    pass


# ------------------------------------------------------------------ small helpers

def prefix_paths(text):
    """Prefix every record path (one starting with all8-rerun-2026-12-07/ or boundary-rfram-2026-12-01/ at a word
    boundary) with experiments/; a path already prefixed and other text are left as they are."""
    return _PREFIX_RE.sub(lambda m: REPO_PREFIX + m.group(1), text)


def paths_in(text):
    """Repository-relative record paths in an already prefixed text (fragments after # dropped)."""
    return [p.rstrip(".:") for p in _PATH_RE.findall(text)]


def row_paths(r):
    """Every record path of an index row, prefixed, in order: file, operands, note."""
    out = [prefix_paths(r["file"])] if r["file"] else []
    for op in r["operands"].split(" | "):
        if op.strip():
            out.append(prefix_paths(op.strip().split("#", 1)[0]))
    out += paths_in(prefix_paths(r["note"]))
    seen, res = set(), []
    for p in out:
        if p not in seen:
            seen.add(p)
            res.append(p)
    return res


def is_proved(value):
    return value not in (DASH, "") and value[0].isdigit()


def proved_count(values):
    return sum(1 for v in values if is_proved(v))


def num(value):
    return decimal.Decimal(value.replace(",", ""))


def median(values):
    """Median of index values (strings), exact in decimal; returns (text, n, middle values as stored)."""
    vs = sorted(values, key=num)
    if not vs:
        raise PaperDataError("median of no values")
    n = len(vs)
    mid = [vs[n // 2]] if n % 2 else [vs[n // 2 - 1], vs[n // 2]]
    m = sum(num(v) for v in mid) / len(mid)
    return format(m.normalize() if m == m.to_integral() else m, "f"), n, mid


def median_label(name, med):
    """Row label of a median: n, and for even n the two middle values it is the mean of."""
    _, n, mid = med
    if len(mid) == 1:
        return "Median %s (n = %d)" % (name, n)
    return "Median %s (n = %d; mean of the two middle values %s and %s)" % (name, n, mid[0], mid[1])


def up(ins):
    return ins.upper()


def md_table(header, rows):
    L = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    L += ["| " + " | ".join(str(c) for c in row) + " |" for row in rows]
    return L


def load_index(path):
    with open(path, newline="", encoding="utf-8") as f:
        rd = csv.DictReader(f)
        return list(rd.fieldnames), list(rd)


# ------------------------------------------------------------------ selection

def item_of(r):
    t, c = r["table"], r["column"]
    if t == "A":
        return 1
    if t == "F" and c == "unit":
        return 2
    if t == "F" and c == "helper":
        return 3
    if t == "B":
        return 4
    if t == "C" and c in C_COLS:
        return 5
    if t == "D" and c == "replay" and r["draw_id"] in REPLAY_RUNS:
        return 6
    if t == "E" and c in E_COLS:
        return 7
    if t == "F" and c in F8_COLS:
        return 8
    return None


def select(rows, expected=None):
    """Rows per item (index order). Refuses on a duplicate key or, with `expected`, a count that differs."""
    items = {k: [] for k in range(1, 9)}
    seen = set()
    for r in rows:
        k = item_of(r)
        if k is None:
            continue
        key = (r["table"], r["column"], r["instruction"], r["quantity"], r["draw_id"])
        if key in seen:
            raise PaperDataError("duplicated index row: table=%s column=%s instruction=%s quantity=%s draw_id=%s"
                                 % key)
        seen.add(key)
        items[k].append(r)
    if expected is not None:
        bad = ["item %d: %d rows, expected %d" % (k, len(items[k]), expected[k])
               for k in sorted(expected) if len(items[k]) != expected[k]]
        if bad:
            raise PaperDataError("selection count differs: " + "; ".join(bad))
    return items


class Rows:
    def __init__(self, rows):
        self.rows = rows

    def find(self, **kw):
        return [r for r in self.rows if all(r[k] == v for k, v in kw.items())]

    def one(self, **kw):
        m = self.find(**kw)
        if len(m) != 1:
            what = ", ".join("%s=%s" % (k, kw[k]) for k in sorted(kw))
            raise PaperDataError("%s index row: %s" % ("missing" if not m else "duplicated", what))
        return m[0]

    def opt(self, **kw):
        m = self.find(**kw)
        if len(m) > 1:
            raise PaperDataError("duplicated index row: %r" % (kw,))
        return m[0] if m else None


# ------------------------------------------------------------------ records sections

def link(path, out_dir, repo):
    target = os.path.relpath(os.path.join(repo, path), out_dir).replace(os.sep, "/")
    if path.endswith("/"):
        target += "/"
    return "[%s](%s)" % (path, target)


def records_section(groups, header, out_dir, repo, intro=None):
    """groups: ordered list of (label cells, [paths]). One row per group, links relative to the .md file."""
    L = ["## Records", ""]
    if intro:
        L += [intro, ""]
    rows = [list(cells) + ["<br>".join(link(p, out_dir, repo) for p in paths)] for cells, paths in groups]
    return L + md_table(list(header) + ["Record files"], rows)


def group_rows(rows, keyf):
    order, by = [], {}
    for r in rows:
        k = keyf(r)
        if k not in by:
            by[k] = []
            order.append(k)
        for p in row_paths(r):
            if p not in by[k]:
                by[k].append(p)
    return [(k, by[k]) for k in order]


def footer(stamp):
    return "Generated by `%s` from `%s` at %s." % (GENERATOR, SOURCE, stamp)


# ------------------------------------------------------------------ item 1: main comparison

def build_main(R, ctx):
    methods = ["B0", "BC", "M1", "BH", "M2", "M3"]
    rows, proved = [], {m: [0, 0, 0] for m in methods}
    repeats = set()
    for ins in INS:
        for p in PROPS:
            cells = []
            for m in methods:
                vals = []
                for k in (1, 2, 3):
                    r = R.one(column=m, instruction=ins, quantity=p, draw_shown=str(k))
                    v = r["value"]
                    if is_proved(v):
                        proved[m][k - 1] += 1
                    mark = ""
                    if m == "BC" and k == 3 and r["draw_id"] == "53":
                        mark = "‡"
                        repeats.add(ins)
                    if m == "M2":
                        if r["status"] == "same run as BH":
                            mark = "§"
                        elif "(M2 branch)" in r["status"]:
                            mark = "¶"
                        else:
                            raise PaperDataError("M2 %s %s draw %s: status %r" % (ins, p, r["draw_id"], r["status"]))
                    vals.append(v + mark)
                cells.append(" / ".join(vals))
            rows.append([up(ins), p] + cells)
    if repeats != REPEAT_CASES:
        raise PaperDataError("registered repeats found for %s, expected %s" % (sorted(repeats), sorted(REPEAT_CASES)))
    sums = {m: sum(proved[m]) for m in methods}
    bad = ["%s %d (expected %d)" % (m, sums[m], e) for m, e in EXPECTED_PROVED.items() if sums[m] != e]
    if bad:
        raise PaperDataError("proved sums differ: " + ", ".join(bad))
    ctx["proved"] = sums
    L = ["# Main comparison: nine instructions, RD and PC, six methods", "",
         "Seconds on the 1,800 s case clock at which the property was proved; one value per draw, `t1 / t2 / t3`; "
         "`%s` = not proved inside 1,800 s. Draws: B0, BC, M1 = record draws 41 / 42 / 43, except BC ADD, XORI, "
         "SRAI, JALR, whose third value is the registered technical repeat, record draw 53 (marked ‡). BH, M2, M3 = "
         "record draws 22 / 23 / 24. M2 shares BH's run unless the unit forked into M2's inner decomposition: "
         "§ = the M2 value is the BH run (same value as BH); ¶ = M2's own branch after a fork (units sw-22, bge-22, "
         "slt-23). Whole seconds are the stored value rounded half up." % DASH, ""]
    L += md_table(["Case", "Prop.", "B0", "BC", "M1", "BH", "M2", "M3"], rows)
    L += ["", "**Properties proved inside 1,800 s** (counted from the table above; of 18 per draw, of 54 in total)",
          ""]
    L += md_table(["Method", "Draw 1", "Draw 2", "Draw 3", "Three draws (of 54)"],
                  [[m] + proved[m] + [sums[m]] for m in methods])
    L += ["", "Draw 1 / 2 / 3 = record draws 41 / 42 / 43 (53 for the ‡ values) for B0, BC, M1 and 22 / 23 / 24 for "
          "BH, M2, M3.", "",
          "## How the values are read", "",
          "`E` = `%s`. The file and field of every value are in `paper-index.csv`." % E, "",
          "- **B0** (draw d = 41, 42, 43): `E/stage-4/b0-1800-d<d>/serv_insn_<case>/b0.json`, field "
          "`/classification/targets/<embedded>::testbench.checker_inst.o_<rd|pc>_wdata_match`: if `label` is "
          "`proven` and `determined_seconds_from_anchor` is at most 1,800, the value is "
          "`determined_seconds_from_anchor`; else `%s`. Validity: `E/stage-4/checks/a8-b0-<case>-<d>.json`, "
          "`valid` true." % DASH,
          "- **BC, M1**: `E/stage-4/cells/a8-<bc|m1r>-<case>-<d>/fresh.json`, field `/credit/<rd|pc>`: if "
          "`credited` is true the value is `offset_seconds`; else `%s`. Validity: `E/stage-4/checks/<cell>.json`, "
          "`valid` true." % DASH,
          "- **BH**: `E/stage-1/tools-global/roots/<case>-<d>/client/cells/a8-g-<case>-<d>/cell.json`, field "
          "`/pair/arms/bh/credited`. Absent: `%s`. Stage `p0` or `retry`: its `t`. Stage `final-shared`, "
          "`final-bh` or `cfinal-bh`: the determination stamp, `/branches/<branch>/<final|cfinal>/dispatch_t` of "
          "the same cell.json + (`t` of the verdict line of the property − `t` of the `wrapper_start` line) in "
          "`E/stage-1/global/<case>-<d>/stamps/a8-g-<case>-<d>-<final|cfinal>-<branch>.jsonl`; `paper-index.csv` "
          "gives both line numbers." % DASH,
          "- **M2**: `/pair/classification` of the same cell.json. `identical_downstream`: one downstream final "
          "serves both arms, M2's value is BH's value (§). `paired_conditional` (fork units): "
          "`/pair/arms/m2/credited/<rd|pc>`; a credit before the fork is BH's run (§); a credit after the fork "
          "(`cfinal-m2`) is M2's own branch (¶), credited at the verdict stamp of that conditional final as for BH.",
          "- **M3**: `E/stage-1/m2c/cells/a8-m2c-<case>-<d>/audit.json`, field `/recomputed/credit/<rd|pc>`: "
          "`credited` true -> `offset_seconds`, else `%s`; the time is the earliest of the shared loop's prefix "
          "credit, the contract learner's own proof and the cut final's stamp." % DASH, ""]
    groups = group_rows(R.rows, lambda r: (r["column"], up(r["instruction"]), r["draw_id"]))
    L += records_section([(k, v) for k, v in groups], ["Method", "Case", "Draw"], ctx["out"], ctx["repo"],
                         intro="One row per method, instruction and record draw; validity records are included.")
    return L


# ------------------------------------------------------------------ item 2: M3 contract session per unit

def build_m3(R, ctx):
    rows = []
    for d in ("22", "23", "24"):
        for ins in INS:
            route = R.one(instruction=ins, draw_id=d, quantity="route")["value"]
            fork = R.opt(instruction=ins, draw_id=d, quantity="fork at")
            if (fork is None) != (route == "identical_downstream"):
                raise PaperDataError("unit %s-%s: route %s, fork row %s" % (ins, d, route, fork is not None))
            sess = R.one(instruction=ins, draw_id=d, quantity="M3 contract session")["value"]
            rows.append(["%s-%s" % (ins, d), route, fork["value"] if fork else "", sess])
    L = ["# M3 contract learning time per unit, draws 22–24", "",
         "One row per unit (instruction and record draw; 27 units). Route = the unit's `pair.classification`: "
         "`identical_downstream` = BH and M2 share one downstream final; `paired_conditional` = a helper was still "
         "unproved at 60 s and the unit took M2's inner decomposition at the fork second shown (case clock, one "
         "decimal). M3 contract session = seconds from the start of M3's contract learner's first step to the end "
         "of its last step, whole seconds half up.", ""]
    L += md_table(["Unit", "Route (`pair.classification`)", "Fork at (s)", "M3 contract session (s)"], rows)
    L += ["", "## How the values are read", "",
          "`E` = `%s`; unit cell = `E/stage-1/tools-global/roots/<case>-<d>/client/cells/a8-g-<case>-<d>/`." % E, "",
          "- **Route**: unit cell `cell.json`, `/pair/classification`; fork second `/pair/fork_t`.",
          "- **M3 contract session**: `E/stage-1/con/runs/a8-c-<case>-<d>/result.json`, `/timing/elapsed_seconds`.",
          ""]
    groups = group_rows(R.rows, lambda r: ("%s-%s" % (r["instruction"], r["draw_id"]),))
    L += records_section(groups, ["Unit"], ctx["out"], ctx["repo"])
    return L


# ------------------------------------------------------------------ item 3: helper fates

_HQ = re.compile(r"^(fate|Jasper s|call wall s|gate reason) (h_\w+)$")


def helper_round(r):
    """Round of a helper row: 2 for the second helper round (child), else 1."""
    if "/b2/child/" in r["field"] or r["field"].startswith("/stages/child-") or \
            "child-" in os.path.basename(r["file"]):
        return 2
    return 1


def helper_table(rows):
    """[(unit, round, helper, {quantity: value})] in index order."""
    order, by = [], {}
    for r in rows:
        m = _HQ.match(r["quantity"])
        if not m:
            raise PaperDataError("helper row with quantity %r" % r["quantity"])
        rnd = helper_round(r)
        key = ("%s-%s" % (r["instruction"], r["draw_id"]), rnd, m.group(2))
        if key not in by:
            by[key] = {}
            order.append(key)
        if m.group(1) in by[key]:
            raise PaperDataError("helper %s: two %s rows" % (key, m.group(1)))
        by[key][m.group(1)] = r["value"]
    for key in order:
        if "fate" not in by[key]:
            raise PaperDataError("helper %s: no fate row" % (key,))
    return [(k[0], k[1], k[2], by[k]) for k in order]


def helper_summary(table):
    fates = []
    for _, _, _, q in table:
        if q["fate"] not in fates:
            fates.append(q["fate"])
    counts = [(f, sum(1 for t in table if t[3]["fate"] == f)) for f in fates]
    wall = median([t[3]["call wall s"] for t in table if "call wall s" in t[3]])
    jas = median([t[3]["Jasper s"] for t in table if "Jasper s" in t[3]])
    return len(table), counts, wall, jas


def build_helpers(R, ctx):
    table = helper_table(R.rows)
    units = []
    for t in table:
        if t[0] not in units:
            units.append(t[0])
    if len(units) != 27:
        raise PaperDataError("helper table covers %d units, expected 27" % len(units))
    n, counts, wall, jas = helper_summary(table)
    ctx["helpers"] = (n, counts, wall, jas)
    rows = [[u, rnd, "`%s`" % h, q["fate"], q.get("Jasper s", ""), q.get("call wall s", ""),
             q.get("gate reason", "")] for u, rnd, h, q in table]
    L = ["# Helper fates and helper proof call times, 27 BH units (draws 22–24)", "",
         "Every helper proposed in the global helper loop of the 27 BH units (shared by BH and M2), one row per "
         "helper, in the order of the records. Round 1 = first helper round, round 2 = second. Fate: `proved`, "
         "`still unproved at 60 s` (the 60 s direct proof on the full design ended undetermined), `rejected before "
         "proof` (the admission gate rejected the text; its reason is shown). Jasper s = Jasper's own reported "
         "proof time of the helper's 60 s direct proof (two decimals); call wall s = the call's wall time "
         "including the queue (one decimal). Empty = no proof call.", ""]
    L += md_table(["Unit", "Round", "Helper", "Fate", "Jasper s", "Call wall s", "Gate reason (rejected only)"], rows)
    L += ["", "**Summary** (counted from the table above)", ""]
    srows = [["Helpers proposed", n]] + [["Fate `%s`" % f, c] for f, c in counts]
    srows += [[median_label("call wall s", wall), wall[0]], [median_label("Jasper s", jas), jas[0]]]
    L += md_table(["Quantity", "Value"], srows)
    L += ["", "## How the values are read", "",
          "`E` = `%s`; unit cell = `E/stage-1/tools-global/roots/<case>-<d>/client/cells/a8-g-<case>-<d>/`." % E, "",
          "- **Helpers and fate**: unit cell `cell.json`, `/b2/batch1/candidates` (round 1) and "
          "`/b2/child/candidates` (round 2); fate = `/b2/<batch1|child>/direct/<helper>`: `proved_global` -> "
          "proved, `pending_global` -> still unproved at 60 s, `null` -> rejected before proof (reason: the "
          "round's gate output `calls/*-gate.out`, `/admission/candidates/[id=<helper>]/reason`).",
          "- **Jasper s**: `calls/NNN-h-proof-<helper>.out` (round 2: `NNN-child-h-proof-<helper>.out`), the JSON "
          "object after the first `{`, `/native_events/0/time`.",
          "- **Call wall s**: `cell.json`, `/stages/<h-proof-<helper>|child-h-proof-<helper>>/call/"
          "elapsed_seconds_including_queue`.", ""]
    groups = []
    for u in units:
        ins, d = u.rsplit("-", 1)
        cell = R.one(instruction=ins, draw_id=d, quantity="fate " + table[[t[0] for t in table].index(u)][2])["file"]
        cell = prefix_paths(cell)
        calls = sorted(set(os.path.dirname(prefix_paths(r["file"])) + "/" for r in R.find(instruction=ins, draw_id=d)
                           if "/calls/" in r["file"]))
        groups.append(((u,), [cell] + calls))
    L += records_section(groups, ["Unit"], ctx["out"], ctx["repo"],
                         intro="Per unit: its `cell.json` and the directory of its call outputs. `paper-index.csv` "
                               "names the file and field of every single value.")
    return L


# ------------------------------------------------------------------ item 4: two cuts

def build_cuts(R, ctx):
    scratch, given, learn = {}, {}, []
    rows = []
    for ins in INS:
        cut1 = {}
        for col in ("BC", "M1"):
            vals = []
            for k in (1, 2, 3):
                r = R.one(column="%s Cut 1" % col, instruction=ins, quantity="contract complete at", draw_shown=str(k))
                vals.append(r["value"] + ("‡" if r["draw_id"] == "53" else ""))
            cut1[col] = " / ".join(vals)
            sc = R.find(column="%s Cut 2 from scratch" % col, instruction=ins, quantity="RD")
            scratch[(col, ins)] = sc[0]["draw_id"] if sc else None
            given[(col, ins)] = R.one(column="%s Cut 2 contract given" % col, instruction=ins, quantity="RD")["draw_id"]

        def cell(col, cond, q):
            cid = (scratch if cond == "from scratch" else given)[(col, ins)]
            if cid is None:
                return "n.r."
            return R.one(column="%s Cut 2 %s" % (col, cond), instruction=ins, quantity=q, draw_id=cid)["value"]

        for q, label in (("RD", "RD"), ("PC", "PC"), ("contract complete at", "Contract complete at (s)"),
                         ("contract rounds", "Contract rounds"), ("final proof starts", "Final proof starts (s)")):
            cells = []
            for col in ("BC", "M1"):
                if q in PROPS:
                    cells.append("see main-comparison.md")
                elif q == "contract complete at":
                    cells.append(cut1[col])
                else:
                    cells.append("")
                cells.append(cell(col, "from scratch", q))
                cells.append("" if q == "contract rounds" else cell(col, "contract given", q))
            rows.append([up(ins) if q == "RD" else "", label] + cells)
    nsc = sorted(set(i for (c, i), v in scratch.items() if v))
    if nsc != sorted(["add", "xori", "srai", "jalr", "sw", "bge"]):
        raise PaperDataError("Cut 2 from scratch covers %s" % nsc)
    for ins, cid in LEARN_RUNS:
        col = "Cut 2 contract learning run"
        rr = R.one(column=col, instruction=ins, draw_id=cid, quantity="contract rounds")["value"]
        tt = R.one(column=col, instruction=ins, draw_id=cid, quantity="contract complete at")["value"]
        learn.append(["`%s`" % cid, up(ins), rr, tt])
    L = ["# The two cuts: Cut 1 (`rf_ram`) and Cut 2 (`rf_ram_if`), BC and M1", "",
         "Seconds on the 1,800 s case clock. Cut 1: the RD / PC values are the BC and M1 columns of "
         "`main-comparison.md` (record draws 41 / 42 / 43, ‡ = registered technical repeat, draw 53); only the time "
         "at which the contract was complete is added here. Cut 2: one draw per cell. From scratch: six "
         "instructions (ANDI, SB, SLT not run: `n.r.`). Contract given: nine instructions. `false cex` = the "
         "property ended with a false counterexample (`abstract_cex_unresolved`); `%s` = not proved inside "
         "1,800 s; `not complete (false cex)` = the contract was not complete because a property ended with a false "
         "counterexample. Contract rounds are shown for the from-scratch cells only." % DASH, ""]
    L += md_table(["Case", "Row", "BC Cut 1 (41 / 42 / 43)", "BC Cut 2 from scratch", "BC Cut 2 contract given",
                   "M1 Cut 1 (41 / 42 / 43)", "M1 Cut 2 from scratch", "M1 Cut 2 contract given"], rows)
    L += ["", "Cut 2 cells: from scratch `rx-<bc|m1r>-<case>-rcasf-1` (ADD: `rcasf-2`; `rcasf-1` of ADD ended in an "
          "infrastructure failure of its final and is not used); contract given `rx-<bc|m1r>-<case>-rcasfs-bge-1` "
          "(BGE: `rcasfs-add-1`).", "",
          "**Runs that learned the contract sets given at Cut 2** (separate runs, BC only, at most ten contract "
          "rounds, 3,600 s clock; seconds on the run's own clock). The BGE set is given to every `rcasfs-bge-1` "
          "cell; the ADD set is given to the two `rcasfs-add-1` cells (BGE).", ""]
    L += md_table(["Run", "Case", "Contract rounds", "Contract complete at (s)"], learn)
    L += ["", "## How the values are read", "",
          "`E` = `%s`, `X` = `%s`." % (E, X), "",
          "- **Cut 2 RD / PC**: `X/cells/<cell>/fresh.json`, field `/credit/<rd|pc>`: `credited` true -> "
          "`offset_seconds` (whole seconds, half up); `label` = `abstract_cex_unresolved` -> `false cex`; else "
          "`%s`. The cell is used only if `/outcome` is `completed` and `/final/label` is `final_completed`." % DASH,
          "- **Final proof starts**: same file, `/final/dispatch_offset` when `/final/launched` is true.",
          "- **Contract complete at** (Cut 1: `E/stage-4/runs/<cell>/guard.jsonl`; Cut 2: "
          "`X/runs/<cell>/guard.jsonl`): the first `step_end` event not followed, before the next `step_start`, by "
          "a `turn_start` of `kind` `contract` is the completion step; value = that line's `monotonic` minus its "
          "`t0` (`paper-index.csv` gives the line number), whole seconds half up. It is an upper bound: the step also "
          "contains the run after the consumer check. For \"contract given\" the step contains the re-proof of the "
          "given laws; the time to learn the set (table of the learning runs) is not included.",
          "- **Contract rounds**: `X/runs/<cell>/guard.jsonl`, the number of lines whose `event` is `turn_start` "
          "and whose `kind` is `contract`.",
          "- **Given set**: each contract-given cell names the run that learned its set in `X/cells/<cell>/"
          "fresh.json`, `/final/report/mapping/contracts/<k>/seed_source_cell`.", ""]
    groups = group_rows(R.rows, lambda r: (r["column"], up(r["instruction"]), r["draw_id"]))
    L += records_section(groups, ["Column", "Case", "Draw / cell"], ctx["out"], ctx["repo"])
    return L


# ------------------------------------------------------------------ item 5: four helper rounds

def build_rounds(R, ctx):
    rows = []
    for run in C_RUNS:
        ins, d = run.rsplit("-", 1)
        q = lambda col, qty: R.one(column=col, instruction=ins, draw_id=d, quantity=qty)["value"]  # noqa: E731
        n = int(q("BH/M3 cap 4", "rounds used"))
        per = ", ".join("%s / %s" % (q("BH/M3 cap 4", "round %d proposed" % k), q("BH/M3 cap 4", "round %d certified"
                                                                                       % k)) for k in range(1, n + 1))
        if R.find(column="BH/M3 cap 4", instruction=ins, draw_id=d, quantity="round %d proposed" % (n + 1)):
            raise PaperDataError("%s: more round rows than rounds used" % run)
        bf = R.opt(column="BH cap 4", instruction=ins, draw_id=d, quantity="final proof starts")
        rows.append([run + ("*" if ins == "add" else ""), n, per, q("BH cap 4", "RD"), q("BH cap 4", "PC"),
                     bf["value"] if bf else "none (no BH final launched)", q("M3 cap 4", "RD"), q("M3 cap 4", "PC"),
                     q("M3 cap 4", "final proof starts")])
    L = ["# Four helper rounds: BH and M3 with at most four helper rounds (13 runs)", "",
         "Seconds on the 1,800 s case clock; `%s` = not proved inside 1,800 s. BH and M3 of a run share one global "
         "helper loop with at most four rounds. Per round: helpers proposed / certified. Each run is compared with "
         "the same instruction's three two-round runs (BH and M3 columns of `main-comparison.md`, draws 22–24)."
         % DASH, ""]
    L += md_table(["Run", "Rounds used", "Proposed / certified per round", "BH RD", "BH PC", "BH final starts",
                   "M3 RD", "M3 PC", "M3 final starts"], rows)
    L += ["", "\\* add-31 and add-32: not discussed in the text of the paper; listed for completeness.", "",
          "## How the values are read", "",
          "`E` = `%s`." % E, "",
          "- **Rounds and helpers**: `E/stage-3/tools-global/q/roots/<run>/client/cells/a8q-g-<run>/cell.json`, list "
          "`/ag/batches` (one entry per round); per round `/ag/batches/<i>/candidates` (proposed) and "
          "`/ag/batches/<i>/certified` (certified), list lengths.",
          "- **BH RD / PC**: same cell.json, `/pair/arms/bh/credited/<rd|pc>`: absent -> `%s`; a loop stage -> its "
          "`t`; stage `final-shared` -> the determination stamp, read as in `main-comparison.md` from "
          "`E/stage-3/global/<run>/stamps/a8q-g-<run>-final-shared.jsonl` and `/branches/shared/final/dispatch_t`."
          % DASH,
          "- **BH final starts**: `/branches/<shared|bh>/final/dispatch_t`; `none` = no BH final launched.",
          "- **M3**: `E/stage-3/m2c/cells/a8q-m2c-<run>/audit.json`, `/recomputed/credit/<rd|pc>` (`credited` -> "
          "`offset_seconds`); final start: `m2c.json` `/final/dispatch` in the same directory.", ""]
    groups = group_rows(R.rows, lambda r: ("%s-%s" % (r["instruction"], r["draw_id"]),))
    L += records_section(groups, ["Run"], ctx["out"], ctx["repo"])
    return L


# ------------------------------------------------------------------ item 6: replay

def build_replay(R, ctx):
    rows = []
    for run in REPLAY_RUNS:
        g = lambda qty: R.one(draw_id=run, quantity=qty)["value"]  # noqa: E731
        helpers = ", ".join("`%s`" % h.strip() for h in g("helpers given").split(","))
        rows.append([run, helpers, g("RD"), g("PC"), g("final limit")])
    L = ["# Replay without the model: BGE helper sets (22 runs)", "",
         "No model call: a stored set of BGE helpers is replayed. Each helper of the set is first proved alone "
         "(60 s each), then RD and PC with the proved helpers assumed under the final limit shown. Values are "
         "seconds from the run's start mark to the determination stamp (one decimal); `not proved in 300 s` refers "
         "to that final proof. Runs: B-35-all = the six helpers of bge-35 (the four-round run that proved BGE); "
         "B-35-wo<k> = all but the k-th of them; C-35-nec = the two helpers found necessary "
         "(`h_decode_and_pc_tracking`, `h_pc_word_aligned`) alone; A-3x-own / D-2x-own = the helpers of BGE run "
         "bge-3x / bge-2x on their own; E-3x / E-2x = those helpers plus the two necessary helpers of bge-35.", ""]
    L += md_table(["Run", "Helpers given", "RD", "PC", "Final limit (s)"], rows)
    L += ["", "## How the values are read", "",
          "`E` = `%s`. Each run's directory is `E/server-runs/<run directory>` (`manifest.json`, `events.jsonl`); "
          "the run's plan is `E/stage-5/runs/<run>/plan.json`." % E, "",
          "- **RD / PC**: in `events.jsonl`, the last `property` event whose `property` contains `o_rd_wdata_match` "
          "/ `o_pc_wdata_match`: if its `status` is `proven`, the value is (`epoch_ms` of the first `cf_determined` "
          "event of that target − `epoch_ms` of the first `cf_mark` event with `mark` `script_start` and no `index`) "
          "/ 1000, rounded once, half up, to one decimal; otherwise `not proved in 300 s`. `paper-index.csv` gives "
          "the three line numbers.",
          "- **Helpers given**: `plan.json` `/helpers`, the `candidate_id` of each entry in order; **final limit**: "
          "`/final_limit_s`.",
          "- Validity: `E/stage-5/checks/s5-results.json`, `/audits/<run>/valid`; every run is valid.", ""]
    groups = group_rows(R.rows, lambda r: (r["draw_id"],))
    L += records_section(groups, ["Run"], ctx["out"], ctx["repo"])
    return L


# ------------------------------------------------------------------ item 7: sharing

def build_sharing(R, ctx):
    cols = ["BH alone", "BH-S T = 600", "BH-S+ (C, T = 600)"]
    rows, cnt = [], {c: [0, 0, 0] for c in cols}
    for ins in INS:
        for p in PROPS:
            cells = []
            for c in cols:
                vals = []
                for k in (1, 2, 3):
                    v = R.one(column=c, instruction=ins, quantity=p, draw_shown=str(k))["value"]
                    cnt[c][k - 1] += is_proved(v)
                    vals.append(v)
                cells.append(" / ".join(vals))
            rows.append([up(ins), p] + cells)
    ctx["sharing"] = cnt
    pool = [[d, R.one(column="pool size T = 600", draw_id=d)["value"]] for d in ("22", "23", "24")]
    re_rows = []
    for ins in INS:
        re_rows.append([up(ins)] + [(lambda r: r["value"] if r else "not run")(
            R.opt(column="pool re-proof T = 600", instruction=ins, draw_id=d)) for d in ("22", "23", "24")])
    L = ["# Sharing helpers across instructions, draws 22–24, T = 600", "",
         "Seconds on the 1,800 s case clock; `%s` = not proved inside 1,800 s; one value per draw, `d22 / d23 / "
         "d24`. BH alone = the BH column of `main-comparison.md` (same records). BH-S T = 600: at second 600 the "
         "helpers certified by all nine BH runs of the draw form a shared pool; an instruction not settled by its "
         "own BH run by then is proved again with the pool. BH-S+ (schedule C, T = 600): the same with the "
         "instruction's own helper loop continuing next to the pool." % DASH, ""]
    L += md_table(["Case", "Prop.", "BH alone", "BH-S T = 600", "BH-S+ (C, T = 600)"], rows)
    L += ["", "**Properties proved inside 1,800 s per draw** (counted from the table above; of 18)", ""]
    L += md_table(["Draw"] + cols, [[d] + [cnt[c][k] for c in cols] for k, d in enumerate(("22", "23", "24"))])
    L += ["", "**Pool size per draw, T = 600** (helpers in the shared pool)", ""]
    L += md_table(["Draw", "Pool size"], pool)
    L += ["", "**Pool re-proof seconds per BH-S run, T = 600** (`pool_phase_s`; `not run` = the instruction was not "
          "in that draw's list: both properties determined by its own BH run by second 600)", ""]
    L += md_table(["Case", "d22", "d23", "d24"], re_rows)
    L += ["", "## How the values are read", "",
          "`E` = `%s`. Credit rule: `E/stage-2/PROTOCOL.md`, section Credit." % E, "",
          "- **BH alone**: as the BH column of `main-comparison.md`.",
          "- **BH-S T = 600**: b = the BH-alone time of the same instruction, property and draw (unrounded). If "
          "b <= 600 the value is b. Otherwise the BH-S run `S-d<d>-T600-<case>`, run directory "
          "`E/server-runs/<run directory>`: in its `events.jsonl` the last `property` event of the target decides "
          "proved (`status` `proven`) or not (`%s`); if proved the value is 600 + (`epoch_ms` of the first "
          "`cf_determined` event of the target / 1000 − run start), run start = `manifest.json` `created_utc` + "
          "`queue_seconds`; `%s` if above 1,800." % (DASH, DASH),
          "- **BH-S+ (C, T = 600)**: if b <= 600 the value is b. Otherwise `E/stage-2/p2/cells/s2c-d<d>-<case>/"
          "cell.json`, `/credits/<rd|pc>`: `credited` true -> `case_s`; else `%s`." % DASH,
          "- **Pool size**: `E/stage-2/pools/d<d>-p2list.json`, `/pool_size`.",
          "- **Pool re-proof seconds**: in the BH-S run directory, `epoch_ms` / 1000 of the last `cf_mark` event "
          "with `mark` `prove_start` and no `index` − run start, rounded once, half up, to one decimal.", ""]
    groups = group_rows(R.rows, lambda r: (r["column"], up(r["instruction"]), r["draw_id"]))
    L += records_section(groups, ["Column", "Case", "Draw"], ctx["out"], ctx["repo"])
    return L


# ------------------------------------------------------------------ item 8: pool helpers and CTI alignment

_CTI_Q = re.compile(r"^round (\d+) (PC\[1:0\]|candidates|(h_\w+) verdict)$")


def build_pool_cti(R, ctx):
    f3 = []
    for r in R.find(column="pool helper PC = fetch address"):
        h = r["quantity"][len("certified at "):]
        f3.append([r["draw_id"], "`%s`" % h, up(r["instruction"]), r["value"],
                   "`%s/%s@%s`" % (r["instruction"], h, r["value"])])
    f4, order, by = [], [], {}
    for col in ("CTI a: BH alone", "CTI b: BH-S+"):
        for r in R.find(column=col):
            m = _CTI_Q.match(r["quantity"])
            if not m:
                raise PaperDataError("CTI row with quantity %r" % r["quantity"])
            key = (col, r["draw_id"], int(m.group(1)))
            if key not in by:
                by[key] = {"verdicts": []}
                order.append(key)
            if m.group(3):
                by[key]["verdicts"].append("`%s` (%s)" % (m.group(3), r["value"]))
            else:
                by[key][m.group(2)] = r
    for key in order:
        b = by[key]
        if "PC[1:0]" not in b or "candidates" not in b:
            raise PaperDataError("CTI %s: missing PC[1:0] or candidates row" % (key,))
        celldir = os.path.dirname(prefix_paths(b["PC[1:0]"]["file"]))
        f4.append([key[0][len("CTI "):], key[1], key[2], "`%s`" % celldir, b["PC[1:0]"]["value"],
                   b["candidates"]["value"], ", ".join(b["verdicts"]) or "none"])
    L = ["# Pool helpers that equate the PC with the fetch address, and what the model was shown for BGE", "",
         "First table: helpers of the T = 600 pools (draws 22–24) whose expression equates the monitored PC with "
         "the fetch address (`<...>debug.pc == <...>ctrl.o_ibus_adr`, either order, whole signals); certified at = "
         "the second stored after `@` in the pool entry (case clock). Second table: for BGE, per helper round, the "
         "two low bits of the monitored PC in frame 0 of the counterexample to induction shown to the model, the "
         "number of candidates it answered, and the candidates that state PC alignment with the verdict of their "
         "own proof (a reading of the expression text, not a stored field). Part a = BH alone (draws 22–24 and the "
         "four-round runs 31–35); part b = BH-S+ (schedule C, T = 600).", ""]
    L += md_table(["Draw", "Helper", "Contributed by", "Certified at (s)", "Pool entry"], f3)
    L += ["", "No pool helper at T = 600 in draws 22–24 states PC alignment.", ""]
    L += md_table(["Part", "Draw", "Round", "Cell directory", "PC[1:0]", "Candidates answered",
                   "Candidates stating alignment (verdict of their own proof)"], f4)
    L += ["", "## How the values are read", "",
          "`E` = `%s`." % E, "",
          "- **Pool helpers**: `E/stage-2/pools/d<d>-pools.json`, `/d<d>-T600/pool/<i>` (text `case/helper@seconds`); "
          "the expression is in `E/stage-2/pools/d<d>-helpers.json`.",
          "- **CTI**: in the cell directory shown, `h-request.json` (round 1) or `h<k>-request.json`, "
          "`/context/trace/frames/0/dut_internal/wrapper.uut.cpu.gen_debug.debug.pc`, last two characters; "
          "answered = entries of `/candidates` in `h[<k>]-response.json`; verdict = `calls/*-<prefix>h-proof-"
          "<helper>.out` `/verdict` (prefix none / `child-` / `ag<k>-` for round 1 / 2 / k; `proved_global` -> "
          "certified, `refuted_global` -> refuted).", ""]
    groups = group_rows(R.rows, lambda r: (r["column"], r["draw_id"]))
    L += records_section(groups, ["Part", "Draw"], ctx["out"], ctx["repo"])
    return L


BUILDERS = [build_main, build_m3, build_helpers, build_cuts, build_rounds, build_replay, build_sharing,
            build_pool_cti]


# ------------------------------------------------------------------ output

def index_csv(fieldnames, items):
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["paper_file"] + fieldnames)
    for k in range(1, 9):
        for r in items[k]:
            out = dict(r)
            out["file"] = prefix_paths(r["file"])
            out["operands"] = prefix_paths(r["operands"])
            out["note"] = prefix_paths(r["note"])
            w.writerow([FILES[k - 1]] + [out[f] for f in fieldnames])
    return buf.getvalue()


def build(index_path, out_dir, repo, stamp):
    fieldnames, rows = load_index(index_path)
    items = select(rows)
    ctx = {"out": out_dir, "repo": repo}
    texts = {}
    for k, b in enumerate(BUILDERS, 1):  # a missing expected row is named here, before the count check
        L = b(Rows(items[k]), ctx)
        texts[FILES[k - 1]] = "\n".join(L + ["", footer(stamp), ""])
    select(rows, EXPECTED)  # every selected row is shown: the counts must be the expected ones
    texts[INDEX_FILE] = index_csv(fieldnames, items)
    csv_paths = [p for k in items for r in items[k] for p in row_paths(r)]
    missing = []  # link targets are resolved relative to out_dir, index paths relative to the repository
    for name, text in texts.items():
        if not name.endswith(".md"):
            continue
        for t in re.findall(r"\]\(([^)]+)\)", text):
            if not os.path.exists(os.path.normpath(os.path.join(out_dir, t))):
                missing.append("%s: %s" % (name, t))
    for p in sorted(set(csv_paths)):
        if not os.path.exists(os.path.join(repo, p)):
            missing.append("index path %s" % p)
    if missing:
        raise PaperDataError("%d paths do not exist: %s" % (len(missing), "; ".join(missing[:10])))
    ctx["n_links"] = sum(len(re.findall(r"\]\(([^)]+)\)", t)) for n, t in texts.items() if n.endswith(".md"))
    ctx["n_paths"] = len(set(csv_paths))
    return items, texts, ctx


def main(argv=None):
    here = os.path.dirname(os.path.abspath(__file__))
    repo0 = os.path.abspath(os.path.join(here, "..", "..", ".."))
    ap = argparse.ArgumentParser(description="Write report/paper-data/ from raw/raw-index.csv.")
    ap.add_argument("--stamp", required=True, help='generation time, from `date` (e.g. --stamp "$(date)")')
    ap.add_argument("--index", default=os.path.join(here, "..", "raw", "raw-index.csv"))
    ap.add_argument("--repo", default=repo0)
    ap.add_argument("--out", default=None)
    a = ap.parse_args(argv)
    repo = os.path.abspath(a.repo)
    out = os.path.abspath(a.out or os.path.join(repo, "report", "paper-data"))
    try:
        items, texts, ctx = build(os.path.abspath(a.index), out, repo, a.stamp)
    except PaperDataError as e:
        print("paper_data: refused: %s" % e, file=sys.stderr)
        return 2
    os.makedirs(out, exist_ok=True)
    for name in FILES + [INDEX_FILE]:
        with open(os.path.join(out, name), "w", encoding="utf-8", newline="\n") as f:
            f.write(texts[name])
    for k in range(1, 9):
        print("item %d %-28s %4d rows" % (k, FILES[k - 1], len(items[k])))
    s = ctx["proved"]
    print("proved inside 1,800 s (of 54): " + ", ".join("%s %d" % (m, s[m]) for m in s))
    n, counts, wall, jas = ctx["helpers"]
    print("helpers: %d proposed; %s; median call wall %s s (n = %d), median Jasper %s s (n = %d)"
          % (n, ", ".join("%s %d" % fc for fc in counts), wall[0], wall[1], jas[0], jas[1]))
    print("files written: %d (%s)" % (len(texts), out))
    print("distinct record paths in paper-index.csv: %d; links: %d; all paths resolved" % (ctx["n_paths"],
                                                                                         ctx["n_links"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
