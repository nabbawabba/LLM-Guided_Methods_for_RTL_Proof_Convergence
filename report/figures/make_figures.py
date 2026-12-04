#!/usr/bin/env python3
"""Generate the report figures (SVG, plus PNG when rsvg-convert is available).

Standard library only. Run from anywhere:  python3 -B make_figures.py
All numbers come from data/*.json and data/*.csv; the script cross-checks
the totals the report quotes and stops if they do not match.
"""
import csv
import json
import math
import os
import shutil
import statistics
import subprocess
import sys
from xml.sax.saxutils import escape

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data")

FONT = "Helvetica, Arial, sans-serif"
MONO = "Menlo, Consolas, 'DejaVu Sans Mono', monospace"
INK = "#222222"
MUTED = "#555555"
GRID = "#e3e3e3"
AXIS = "#444444"

# One colour per method in every chart (Okabe-Ito based, colour-blind safe).
ARM = {"B0": "#8C8C8C", "BC": "#56B4E9", "M1": "#E69F00", "BH": "#1F4E8C", "M3": "#009E73"}
ARM_LABEL = {"B0": "B0", "BC": "BC", "M1": "M1", "BH": "BH (= M2)", "M3": "M3"}
FULL = "#1F4E8C"      # step / final on the full design
CUT = "#D55E00"       # step / final on the cut model (Cut 1 in fig01)
CUT2 = "#7B3294"      # Cut 2 (rf_ram_if)
FULL_TINT = "#DCE6F2"
CUT_TINT = "#FBE3D3"
NOTPROVED = "#B00020"


def load(name):
    with open(os.path.join(DATA, name)) as f:
        return json.load(f)


def fmt(v):
    """Seconds with thousands separators; one decimal below 10."""
    if v is None:
        return "not proved"
    if abs(v) < 10 and v != int(v):
        return f"{v:.1f}"
    return f"{v:,.0f}"


# --------------------------------------------------------------------------- SVG
class SVG:
    def __init__(self, w, h):
        self.w, self.h = w, h
        self.defs = []
        self.body = []
        self._ids = set()

    # definitions -----------------------------------------------------------
    def hatch(self, color, bg="#ffffff", stripe=None, spacing=7, width=2.6, angle=45):
        pid = f"h_{color.strip('#')}_{bg.strip('#')}_{angle}"
        if pid not in self._ids:
            self._ids.add(pid)
            stripe = stripe or color
            self.defs.append(
                f'<pattern id="{pid}" patternUnits="userSpaceOnUse" width="{spacing}" height="{spacing}" '
                f'patternTransform="rotate({angle})"><rect width="{spacing}" height="{spacing}" fill="{bg}"/>'
                f'<line x1="0" y1="0" x2="0" y2="{spacing}" stroke="{stripe}" stroke-width="{width}"/></pattern>')
        return f"url(#{pid})"

    def marker(self, color):
        mid = f"a_{color.strip('#')}"
        if mid not in self._ids:
            self._ids.add(mid)
            self.defs.append(
                f'<marker id="{mid}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" '
                f'orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="{color}"/></marker>')
        return f"url(#{mid})"

    # primitives ------------------------------------------------------------
    def rect(self, x, y, w, h, fill="none", stroke="none", sw=1.0, dash=None, rx=0, opacity=None):
        d = f' stroke-dasharray="{dash}"' if dash else ""
        o = f' fill-opacity="{opacity}"' if opacity is not None else ""
        self.body.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{rx}" '
                         f'fill="{fill}" stroke="{stroke}" stroke-width="{sw}"{d}{o}/>')

    def line(self, x1, y1, x2, y2, stroke=INK, sw=1.0, dash=None, arrow=False, start_arrow=False, cap="butt"):
        d = f' stroke-dasharray="{dash}"' if dash else ""
        m = f' marker-end="{self.marker(stroke)}"' if arrow else ""
        if start_arrow:
            m += f' marker-start="{self.marker(stroke)}"'
        self.body.append(f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" stroke="{stroke}" '
                         f'stroke-width="{sw}" stroke-linecap="{cap}"{d}{m}/>')

    def path(self, d, fill="none", stroke=INK, sw=1.0, dash=None, arrow=False, opacity=None):
        ds = f' stroke-dasharray="{dash}"' if dash else ""
        m = f' marker-end="{self.marker(stroke)}"' if arrow else ""
        o = f' fill-opacity="{opacity}"' if opacity is not None else ""
        self.body.append(f'<path d="{d}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}"{ds}{m}{o}/>')

    def circle(self, cx, cy, r, fill="none", stroke="none", sw=1.0):
        self.body.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}"/>')

    def ellipse(self, cx, cy, rx, ry, fill="none", stroke="none", sw=1.0, dash=None):
        d = f' stroke-dasharray="{dash}"' if dash else ""
        self.body.append(f'<ellipse cx="{cx}" cy="{cy}" rx="{rx}" ry="{ry}" fill="{fill}" stroke="{stroke}" '
                         f'stroke-width="{sw}"{d}/>')

    def poly(self, pts, fill="none", stroke="none", sw=1.0, opacity=None):
        p = " ".join(f"{x:.1f},{y:.1f}" for x, y in pts)
        o = f' fill-opacity="{opacity}"' if opacity is not None else ""
        self.body.append(f'<polygon points="{p}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}"{o}/>')

    def text(self, x, y, s, size=16, anchor="start", weight="normal", fill=INK, rotate=None,
             family=FONT, italic=False, lh=1.25, baseline=None):
        lines = str(s).split("\n")
        tr = f' transform="rotate({rotate} {x:.1f} {y:.1f})"' if rotate is not None else ""
        st = ' font-style="italic"' if italic else ""
        bl = f' dominant-baseline="{baseline}"' if baseline else ""
        if len(lines) == 1:
            self.body.append(f'<text x="{x:.1f}" y="{y:.1f}" font-family="{family}" font-size="{size}" '
                             f'text-anchor="{anchor}" font-weight="{weight}" fill="{fill}"{st}{bl}{tr}>'
                             f'{escape(lines[0])}</text>')
            return
        spans = "".join(
            f'<tspan x="{x:.1f}" dy="{0 if i == 0 else size * lh:.1f}">{escape(t)}</tspan>' for i, t in enumerate(lines))
        self.body.append(f'<text x="{x:.1f}" y="{y:.1f}" font-family="{family}" font-size="{size}" '
                         f'text-anchor="{anchor}" font-weight="{weight}" fill="{fill}"{st}{bl}{tr}>{spans}</text>')

    def save(self, name):
        out = os.path.join(HERE, name + ".svg")
        with open(out, "w") as f:
            f.write(f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.w}" height="{self.h}" '
                    f'viewBox="0 0 {self.w} {self.h}">\n')
            f.write(f'<rect x="0" y="0" width="{self.w}" height="{self.h}" fill="#ffffff"/>\n')
            if self.defs:
                f.write("<defs>" + "".join(self.defs) + "</defs>\n")
            f.write("\n".join(self.body))
            f.write("\n</svg>\n")
        return out


# ------------------------------------------------------------------ axis helpers
class Lin:
    def __init__(self, d0, d1, r0, r1):
        self.d0, self.d1, self.r0, self.r1 = d0, d1, r0, r1

    def __call__(self, v):
        return self.r0 + (v - self.d0) / (self.d1 - self.d0) * (self.r1 - self.r0)


class Log:
    def __init__(self, d0, d1, r0, r1):
        self.l0, self.l1, self.r0, self.r1 = math.log10(d0), math.log10(d1), r0, r1

    def __call__(self, v):
        return self.r0 + (math.log10(v) - self.l0) / (self.l1 - self.l0) * (self.r1 - self.r0)


def y_axis(s, sc, ticks, x0, x1, label=None, size=15, fmtf=None, grid=True, label_x=None):
    fmtf = fmtf or (lambda v: f"{v:,.0f}")
    for t in ticks:
        y = sc(t)
        if grid:
            s.line(x0, y, x1, y, stroke=GRID, sw=1)
        s.line(x0 - 5, y, x0, y, stroke=AXIS, sw=1.2)
        s.text(x0 - 9, y + size * 0.35, fmtf(t), size=size, anchor="end", fill=MUTED)
    s.line(x0, sc(ticks[0]), x0, sc(ticks[-1]), stroke=AXIS, sw=1.2)
    if label:
        ymid = (sc(ticks[0]) + sc(ticks[-1])) / 2
        lx = label_x if label_x is not None else x0 - 62
        s.text(lx, ymid, label, size=size + 1, anchor="middle", rotate=-90, fill=INK)


def x_axis(s, sc, ticks, y0, y1, label=None, size=15, fmtf=None, grid=True, label_dy=46):
    fmtf = fmtf or (lambda v: f"{v:,.0f}")
    for t in ticks:
        x = sc(t)
        if grid:
            s.line(x, y0, x, y1, stroke=GRID, sw=1)
        s.line(x, y0, x, y0 + 5, stroke=AXIS, sw=1.2)
        s.text(x, y0 + 22, fmtf(t), size=size, anchor="middle", fill=MUTED)
    s.line(sc(ticks[0]), y0, sc(ticks[-1]), y0, stroke=AXIS, sw=1.2)
    if label:
        s.text((sc(ticks[0]) + sc(ticks[-1])) / 2, y0 + label_dy, label, size=size + 1, anchor="middle")


def marker_shape(s, kind, x, y, color, r=7, filled=True, sw=2.4):
    fill = color if filled else "#ffffff"
    if kind == "circle":
        s.circle(x, y, r, fill=fill, stroke=color, sw=sw)
    elif kind == "square":
        s.rect(x - r, y - r, 2 * r, 2 * r, fill=fill, stroke=color, sw=sw)
    elif kind == "diamond":
        s.poly([(x, y - r * 1.3), (x + r * 1.3, y), (x, y + r * 1.3), (x - r * 1.3, y)], fill=fill, stroke=color, sw=sw)
    elif kind == "triangle":
        s.poly([(x, y - r * 1.25), (x + r * 1.15, y + r * 0.85), (x - r * 1.15, y + r * 0.85)], fill=fill, stroke=color, sw=sw)
    elif kind == "x":
        s.line(x - r, y - r, x + r, y + r, stroke=color, sw=sw + 0.6)
        s.line(x - r, y + r, x + r, y - r, stroke=color, sw=sw + 0.6)


def legend_row(s, x, y, items, size=15, gap=34):
    """items: list of (draw_fn(x, y), label). Returns end x."""
    cx = x
    for draw, label in items:
        draw(cx, y)
        s.text(cx + 40, y + size * 0.35, label, size=size)
        cx += 40 + len(label) * size * 0.56 + gap
    return cx


def box(s, x, y, w, h, text, fill, stroke, size=16, dash=None, weight="normal", sw=2.4, family=FONT, rx=8, fill_text=INK):
    s.rect(x, y, w, h, fill=fill, stroke=stroke, sw=sw, dash=dash, rx=rx)
    lines = text.split("\n")
    lh = size * 1.25
    y0 = y + h / 2 - (len(lines) - 1) * lh / 2 + size * 0.35
    s.text(x + w / 2, y0, text, size=size, anchor="middle", weight=weight, family=family, fill=fill_text)


# ------------------------------------------------------------------ cross-checks
def proved_counts(main):
    out = {}
    for arm in main["arms"]:
        out[arm] = [sum(1 for r in main["rows"] if r[arm][k] is not None) for k in (0, 1)]
    return out


def check(cond, msg, problems):
    if not cond:
        problems.append(msg)


def cross_check():
    problems = []
    main = load("main_table.json")
    check(len(main["rows"]) == 18, f"main table has {len(main['rows'])} rows, expected 18", problems)
    pc = proved_counts(main)
    for arm, exp in main["expected_proved_of_18"].items():
        check(pc[arm] == exp, f"main table {arm}: proved {pc[arm]} vs expected {exp}", problems)

    t33 = load("final_cut_vs_full.json")
    four = [r for r in t33["rows"] if None not in r["pc_full"] + r["pc_cut"]]
    both = sum(1 for r in four if r["pc_verdict"] == "cut_both")
    mixed = sum(1 for r in four if r["pc_verdict"] == "mixed")
    fullb = sum(1 for r in four if r["pc_verdict"] == "full_both")
    e = t33["expected"]
    check(len(four) == e["pc_sets_all_four"], f"table 3-3: {len(four)} PC sets with four values", problems)
    check((both, mixed, fullb) == (e["cut_faster_both"], e["mixed"], e["full_faster_both"]),
          f"table 3-3 verdicts {both}/{mixed}/{fullb}", problems)
    # recompute the verdict from the numbers (ties at the source's rounding count as cut faster)
    for r in four:
        fa = [c <= f for c, f in zip(r["pc_cut"], r["pc_full"])]
        sl = [c >= f for c, f in zip(r["pc_cut"], r["pc_full"])]
        comp = "cut_both" if all(fa) else ("full_both" if all(sl) else "mixed")
        check(comp == r["pc_verdict"], f"table 3-3 {r['set']}: recomputed {comp} vs source {r['pc_verdict']}", problems)

    hs = load("helper_screen_summary.json")
    rows = [r for r in read_helpers() if r["jobs"] == hs["pooled_filter"]["jobs"]]
    proved = [float(r["call_wall_s"]) for r in rows if r["outcome"] == "proved"]
    ex = hs["expected"]
    check(len(rows) == ex["screened"], f"helpers screened {len(rows)}", problems)
    check(len(proved) == ex["proved"], f"helpers proved {len(proved)}", problems)
    check(sum(r["outcome"] == "refuted" for r in rows) == ex["refuted"], "helpers refuted", problems)
    check(sum(r["outcome"] == "pending" for r in rows) == ex["pending"], "helpers pending", problems)
    check(round(statistics.median(proved), 1) == ex["median_proved_s"],
          f"helper median {statistics.median(proved):.2f}", problems)

    c2 = load("cut2.json")["proved_by_cut"]
    for arm in ("BC", "M1"):
        n = sum(v is not None for r in c2["cut2_rows"] for v in r[arm])
        check(n == c2["expected"][arm]["cut2"], f"Cut 2 {arm}: {n} proved", problems)
        check(pc[arm] == c2["expected"][arm]["cut1"], f"Cut 1 {arm}: {pc[arm]}", problems)

    t22 = load("m3_clock_vs_added.json")
    for r in t22["rows"]:
        if r["m3_clock"] is not None:
            check(r["m3_clock"] + r["C"] == r["m3_added"], f"table 2-2 {r['draw']}: clock + C != added", problems)
    n16 = sum(1 for r in t22["rows"] if r["m3_clock"] is not None and r["bh"] is not None)
    # The source text says "16 draws"; the table itself has 15 rows with both PC times (see README).
    check(n16 == 15, f"table 2-2: {n16} draws with both PC", problems)

    if problems:
        print("CROSS-CHECK FAILED:")
        for p in problems:
            print("  -", p)
        sys.exit(1)
    print("cross-check ok:", pc, f"table3-3 {both}/{mixed}/{fullb}", f"helpers {len(rows)}/{len(proved)}")


def read_helpers():
    with open(os.path.join(DATA, "helper_screen_times.csv")) as f:
        return list(csv.DictReader(f))


# =================================================================== figures
def fig01():
    s = SVG(1100, 830)
    mono = MONO
    # checker
    box(s, 40, 20, 470, 78, "riscv-formal checker\n(properties: RD value, next PC)", "#F4F4F4", "#555555",
        size=17)
    # container
    s.rect(18, 140, 1064, 560, fill="none", stroke="#9A9A9A", sw=1.8, dash="2 5", rx=12)
    s.text(36, 168, "SERV top level", size=16, fill=MUTED, weight="bold")
    # cut regions (drawn before blocks)
    s.rect(438, 188, 634, 448, fill="none", stroke=CUT2, sw=3, dash="14 8", rx=14)
    s.rect(826, 204, 236, 416, fill="none", stroke=CUT, sw=3.4, rx=10)
    s.text(448, 662, "Cut 2 boundary", size=16, fill=CUT2, weight="bold")
    s.text(836, 662, "Cut 1 boundary", size=16, fill=CUT, weight="bold")
    # blocks
    blocks = [(50, 270, "cpu", "decode, control,\nALU, PC"),
              (460, 660, "rf_ram_if", "serial adapter,\n11 registers"),
              (846, 1046, "rf_ram", "register file,\n576 words")]
    for x0, x1, name, sub in blocks:
        s.rect(x0, 222, x1 - x0, 376, fill="#FAFAFA", stroke="#333333", sw=2.2, rx=8)
        s.text((x0 + x1) / 2, 400, name, size=20, anchor="middle", weight="bold", family=mono)
        s.text((x0 + x1) / 2, 428, sub, size=16, anchor="middle", fill=MUTED)
    # rvfi trace
    s.line(160, 222, 160, 100, stroke="#333333", sw=2.2, arrow=True)
    s.text(172, 128, "rvfi trace", size=16, family=mono)

    neutral = "#6A6A6A"

    def sig(xa, xb, y, label, color, dash=None, sw=2.2):
        s.line(xa, y, xb, y, stroke=color, sw=sw, dash=dash, arrow=True)
        s.text((xa + xb) / 2, y - 7, label, size=15, anchor="middle", family=mono,
               fill=color if color != neutral else INK, weight="bold" if color != neutral else "normal")

    # cpu -> rf_ram_if (not freed)
    for i, lab in enumerate(["i_rreq", "i_wreq", "register ids", "write data"]):
        sig(272, 458, 262 + i * 44, lab, neutral)
    # rf_ram_if -> cpu (freed by Cut 2)
    for i, lab in enumerate(["o_ready", "o_rdata0", "o_rdata1"]):
        sig(458, 272, 470 + i * 48, lab, CUT2, dash="10 6", sw=3)
    # rf_ram_if -> rf_ram (freed by Cut 2)
    for i, lab in enumerate(["o_raddr[10]", "o_ren", "o_waddr[10]", "o_wen", "o_wdata[2]"]):
        sig(662, 844, 258 + i * 46, lab, CUT2, dash="10 6", sw=3)
    # rf_ram -> rf_ram_if (freed by Cut 1)
    sig(844, 662, 548, "o_rdata[2]", CUT, sw=3.6)

    # legend
    ly = 728
    s.line(40, ly, 100, ly, stroke=CUT, sw=3.6)
    s.text(112, ly + 5, "Cut 1 (at rf_ram): frees o_rdata (2 bits); the 576 memory words are abstracted", size=16)
    s.line(40, ly + 34, 100, ly + 34, stroke=CUT2, sw=3, dash="10 6")
    s.text(112, ly + 39, "Cut 2 (at rf_ram_if): frees all 8 outputs of rf_ram_if (27 bits); its 11 registers and rf_ram are abstracted",
           size=16)
    s.line(40, ly + 68, 100, ly + 68, stroke=neutral, sw=2.2)
    s.text(112, ly + 73, "not freed in either cut", size=16)
    return s.save("fig01-modules-and-cuts")


def fig02():
    s = SVG(1100, 600)
    cols = [(130, 400), (470, 740), (810, 1080)]
    rows = {"M1": 50, "M2": 200, "M3": 350}
    h = 90

    def step(ci, y, text, where, dash=None, x0=None, x1=None, hh=h):
        a, b = cols[ci] if x0 is None else (x0, x1)
        fill, stroke = (CUT_TINT, CUT) if where == "cut" else (FULL_TINT, FULL)
        box(s, a, y, b - a, hh, text, fill, stroke, size=16, dash=dash)

    def arrow(xa, ya, xb, yb):
        s.line(xa, ya, xb, yb, stroke="#333333", sw=2.2, arrow=True)

    for name, y in rows.items():
        color = ARM["M1"] if name == "M1" else (ARM["BH"] if name == "M2" else ARM["M3"])
        s.rect(20, y + 12, 8, h - 24 if name != "M3" else 170 - 24, fill=color)
        s.text(40, y + (h if name != "M3" else 170) / 2 + 9, name, size=26, weight="bold")

    y = rows["M1"]
    step(0, y, "Cut, learn contract", "cut")
    step(1, y, "Learn helpers from CTI\non the cut", "cut")
    step(2, y, "Prove property\non the cut", "cut")
    arrow(402, y + h / 2, 468, y + h / 2)
    arrow(742, y + h / 2, 808, y + h / 2)

    y = rows["M2"]
    step(0, y, "Learn helpers from CTI\non the full design", "full")
    step(1, y, "Cut only if a helper is stuck\n(1 of 47 runs)", "cut", dash="9 6")
    step(2, y, "Prove property\non the full design", "full")
    arrow(402, y + h / 2, 468, y + h / 2)
    arrow(742, y + h / 2, 808, y + h / 2)

    y = rows["M3"]
    step(0, y, "Learn helpers H from CTI on the full design", "full", x0=130, x1=740, hh=72)
    step(0, y + 98, "Learn contract C on the cut", "cut", x0=130, x1=740, hh=72)
    s.text(435, y + 90, "in parallel", size=15, anchor="middle", fill=MUTED, italic=True)
    step(2, y + 25, "Prove property on the cut\nwith H + C", "cut", hh=120)
    arrow(742, y + 36, 808, y + 70)
    arrow(742, y + 134, 808, y + 100)

    ly = 560
    s.rect(130, ly - 14, 34, 22, fill=CUT_TINT, stroke=CUT, sw=2.4, rx=4)
    s.text(174, ly + 3, "step on the cut model (contract assumed at the boundary)", size=16)
    s.rect(650, ly - 14, 34, 22, fill=FULL_TINT, stroke=FULL, sw=2.4, rx=4)
    s.text(694, ly + 3, "step on the full design", size=16)
    s.rect(900, ly - 14, 34, 22, fill="#ffffff", stroke="#555555", sw=2.4, dash="7 5", rx=4)
    s.text(944, ly + 3, "conditional", size=16)
    return s.save("fig02-methods")


def fig03():
    s = SVG(1100, 680)
    cx = [(360, 620), (760, 1020)]
    ry = [(110, 230), (310, 430), (510, 630)]
    s.text(490, 70, "Final proof on\nthe full design", size=17, anchor="middle", weight="bold")
    s.text(890, 70, "Final proof on the cut\nmodel with contract", size=17, anchor="middle", weight="bold")
    s.text(25, 70, "Helpers", size=17, weight="bold")
    heads = ["No helpers", "Helpers learned on\nthe cut (local)", "Helpers learned on the\nfull design (global)"]
    for (a, b), t in zip(ry, heads):
        s.text(25, (a + b) / 2 - 4, t, size=17)
    cells = {(0, 0): ("B0", "direct proof"), (0, 1): ("BC", "cut + contract"),
             (1, 0): (None, ""), (1, 1): ("M1", "cut + contract\n+ local helpers"),
             (2, 0): ("BH", "M2 adds a cut step that\nalmost never triggers"), (2, 1): ("M3", "global helpers\n+ contract")}
    for (r, c), (arm, sub) in cells.items():
        x0, x1 = cx[c]
        y0, y1 = ry[r]
        if arm is None:
            s.rect(x0, y0, x1 - x0, y1 - y0, fill="#F2F2F2", stroke="#BBBBBB", sw=1.5, rx=10)
            s.text((x0 + x1) / 2, (y0 + y1) / 2 + 12, "—", size=34, anchor="middle", fill="#999999")
            continue
        col = ARM[arm]
        s.rect(x0, y0, x1 - x0, y1 - y0, fill="#ffffff", stroke=col, sw=3.2, rx=10)
        s.rect(x0, y0, 12, y1 - y0, fill=col, rx=0)
        title = "BH (= M2)" if arm == "BH" else arm
        s.text((x0 + x1) / 2 + 6, y0 + 44, title, size=30, anchor="middle", weight="bold")
        s.text((x0 + x1) / 2 + 6, y0 + 76, sub, size=15, anchor="middle", fill=MUTED)

    # one-factor arrows
    def harrow(r, label):
        y = (ry[r][0] + ry[r][1]) / 2
        s.line(cx[0][1] + 6, y, cx[1][0] - 6, y, stroke=INK, sw=2.6, arrow=True)
        s.text((cx[0][1] + cx[1][0]) / 2, y - 14 - 17, label, size=15, anchor="middle")

    harrow(0, "cuts, learns\na contract")
    harrow(2, "moves the final\nproof to the cut")
    xm = (cx[1][0] + cx[1][1]) / 2
    s.line(xm, ry[0][1] + 6, xm, ry[1][0] - 6, stroke=INK, sw=2.6, arrow=True)
    s.text(xm + 14, (ry[0][1] + ry[1][0]) / 2 + 6, "adds helpers", size=15)
    return s.save("fig03-method-grid")


def fig04():
    main = load("main_table.json")
    pc = proved_counts(main)
    s = SVG(1000, 520)
    x0, x1, yt, yb = 90, 980, 70, 430
    ys = Lin(0, 18, yb, yt)
    y_axis(s, ys, list(range(0, 19, 3)), x0, x1, label="Properties proved (of 18)", label_x=34)
    arms = main["arms"]
    gw = (x1 - x0) / len(arms)
    bw = 46
    for i, arm in enumerate(arms):
        gx = x0 + gw * (i + 0.5)
        for k in (0, 1):
            v = pc[arm][k]
            bx = gx - bw - 4 if k == 0 else gx + 4
            fill = ARM[arm] if k == 0 else s.hatch(ARM[arm], bg="#ffffff", width=3.2, spacing=8)
            s.rect(bx, ys(v), bw, yb - ys(v), fill=fill, stroke=ARM[arm], sw=2)
            s.text(bx + bw / 2, ys(v) - 8, f"{v}", size=17, anchor="middle", weight="bold")
        s.text(gx, yb + 28, ARM_LABEL[arm], size=17, anchor="middle", weight="bold")
    s.line(x0, yb, x1, yb, stroke=AXIS, sw=1.4)
    lx = 560
    s.rect(lx, 22, 30, 20, fill="#777777", stroke="#777777", sw=2)
    s.text(lx + 40, 38, "draw 1", size=16)
    s.rect(lx + 140, 22, 30, 20, fill=s.hatch("#777777", width=3.2, spacing=8), stroke="#777777", sw=2)
    s.text(lx + 180, 38, "draw 2", size=16)
    s.text(x0, 496, "Cut 1 (rf_ram), 1,800 s per case, 9 cases x 2 properties (RD, PC).", size=15, fill=MUTED)
    return s.save("fig04-rq1-proved-counts")


def fig05():
    main = load("main_table.json")
    arms = main["arms"]
    pc = proved_counts(main)
    cw, ch = 140, 30
    x0, y0 = 150, 70
    s = SVG(x0 + cw * len(arms) + 40, y0 + ch * 18 + 170)
    shade = {2: "#2F5F8A", 1: "#A9C8E3", 0: "#F3F3F3"}
    for j, arm in enumerate(arms):
        cx = x0 + cw * (j + 0.5)
        s.text(cx, y0 - 26, ARM_LABEL[arm], size=17, anchor="middle", weight="bold")
        s.rect(x0 + cw * j + 10, y0 - 16, cw - 20, 6, fill=ARM[arm])
    for i, r in enumerate(main["rows"]):
        y = y0 + ch * i
        s.text(x0 - 12, y + ch / 2 + 5.5, f"{r['case']} {r['prop']}", size=16, anchor="end")
        for j, arm in enumerate(arms):
            v = r[arm]
            n = sum(t is not None for t in v)
            x = x0 + cw * j
            s.rect(x, y, cw, ch, fill=shade[n], stroke="#ffffff", sw=2)
            for k in (0, 1):
                mx = x + cw / 2 + (-13 if k == 0 else 13)
                if v[k] is not None:
                    s.circle(mx, y + ch / 2, 7, fill="#111111", stroke="#ffffff", sw=2)
                else:
                    s.circle(mx, y + ch / 2, 6.5, fill="#ffffff", stroke="#111111", sw=2)
        if i % 2 == 1 and i < 17:
            s.line(x0 - 100, y + ch, x0 + cw * len(arms), y + ch, stroke="#888888", sw=1.2)
    yb = y0 + ch * 18
    s.text(x0 - 12, yb + 28, "proved", size=16, anchor="end", weight="bold")
    for j, arm in enumerate(arms):
        s.text(x0 + cw * (j + 0.5), yb + 28, f"{pc[arm][0]} / {pc[arm][1]}", size=17, anchor="middle", weight="bold")
    ly = yb + 70
    items = [(2, (True, True), "proved in both draws"), (1, (True, False), "proved in one draw"),
             (0, (False, False), "not proved in either draw")]
    lx = 30
    for n, marks, lab in items:
        s.rect(lx, ly - 15, 64, 30, fill=shade[n], stroke="#bbbbbb", sw=1)
        for k, m in enumerate(marks):
            mx = lx + 32 + (-13 if k == 0 else 13)
            if m:
                s.circle(mx, ly, 7, fill="#111111", stroke="#ffffff", sw=2)
            else:
                s.circle(mx, ly, 6.5, fill="#ffffff", stroke="#111111", sw=2)
        s.text(lx + 74, ly + 5.5, lab, size=16)
        lx += 74 + len(lab) * 16 * 0.55 + 30
    s.text(30, ly + 46, "Marks: left = draw 1, right = draw 2; filled = proved within 1,800 s.", size=15, fill=MUTED)
    return s.save("fig05-rq1-solved-matrix")


def fig06():
    main = load("main_table.json")
    pc = proved_counts(main)
    s = SVG(1100, 700)
    # panel frames
    for x, title in ((20, "What the contract fixes"), (570, "What a helper fixes")):
        s.rect(x, 20, 510, 580, fill="#ffffff", stroke="#C8C8C8", sw=1.5, rx=12)
        s.text(x + 255, 54, title, size=20, anchor="middle", weight="bold")
    # left panel
    L = 45
    W = 460
    box(s, L, 78, W, 64, "Cut model: rf_ram's read data o_rdata\nbecomes a free input", CUT_TINT, CUT, size=16)
    s.line(L + W / 2, 144, L + W / 2, 172, stroke="#333333", sw=2.2, arrow=True)
    box(s, L, 174, W, 108,
        "Counterexample found on the cut:\ncpu reads x0, the free input returns 1 (x0 ≠ 0)\n"
        "Spurious: the real rf_ram always returns 0 for x0", "#FDECEC", NOTPROVED, size=16)
    s.line(L + W / 2, 284, L + W / 2, 330, stroke="#333333", sw=2.2, arrow=True)
    s.text(L + W / 2 + 12, 312, "learn a contract", size=15, fill=MUTED, italic=True)
    box(s, L, 332, W, 84, "Contract: reading x0 returns 0\n(proved on rf_ram, assumed on the cut)", "#ffffff", CUT,
        size=16, sw=3.2)
    s.line(L + W / 2, 418, L + W / 2, 446, stroke="#333333", sw=2.2, arrow=True)
    box(s, L, 448, W, 84, "This counterexample is gone.\nThe property can still fail the induction step.",
        "#EEF7EE", "#2E7D32", size=16)
    s.text(L + W / 2, 566, "Removes behaviour the real module cannot produce.", size=15, anchor="middle", fill=MUTED)

    # right panel: state space
    R = 595
    s.rect(R, 78, 460, 300, fill="#FAFAFA", stroke="#888888", sw=1.5, rx=6)
    s.text(R + 12, 100, "all states of the model", size=15, fill=MUTED)
    s.ellipse(R + 170, 258, 160, 104, fill="none", stroke=ARM["M1"], sw=3, dash="10 6")
    s.ellipse(R + 165, 262, 112, 70, fill="#E3F2E3", stroke="#2E7D32", sw=2)
    s.text(R + 165, 259, "reachable states", size=16, anchor="middle")
    s.text(R + 165, 279, "(property holds)", size=14, anchor="middle", fill=MUTED)
    s.text(R + 170, 140, "helper: counter is one-hot", size=15, anchor="middle", fill="#9A5B00", weight="bold")
    sx, sy = R + 385, 175
    bx, by = R + 390, 320
    s.circle(sx, sy, 9, fill="#ffffff", stroke=NOTPROVED, sw=3)
    s.text(sx - 30, sy - 18, "s: counter = 0110", size=15, anchor="middle", family=MONO)
    s.text(sx - 14, sy + 32, "(two bits set)", size=14, anchor="middle", fill=MUTED)
    s.line(sx, sy + 40, bx, by - 14, stroke=NOTPROVED, sw=2.4, arrow=True)
    s.text(sx + 12, (sy + by) / 2 + 18, "one step", size=14, fill=NOTPROVED)
    marker_shape(s, "x", bx, by, NOTPROVED, r=8)
    s.text(bx - 16, by + 28, "property fails", size=15, anchor="middle", fill=NOTPROVED)
    box(s, R, 400, 460, 64, "Induction step fails from s,\nalthough s is never reached.", "#FDECEC", NOTPROVED, size=16)
    s.line(R + 230, 466, R + 230, 494, stroke="#333333", sw=2.2, arrow=True)
    box(s, R, 496, 460, 64, "Helper 'counter is one-hot' (proved) excludes s:\nthe induction step can close.",
        "#EEF7EE", "#2E7D32", size=16)
    s.text(R + 230, 584, "Removes states the CPU itself never reaches.", size=15, anchor="middle", fill=MUTED)

    s.text(550, 640,
           f"Contract only (BC): {pc['BC'][0]} / {pc['BC'][1]} properties proved, B0: {pc['B0'][0]} / {pc['B0'][1]}."
           f"   Contract + helpers (M1): {pc['M1'][0]} / {pc['M1'][1]}.",
           size=17, anchor="middle", weight="bold")
    s.text(550, 672, "(of 18, Cut 1, 1,800 s, draw 1 / draw 2)", size=15, anchor="middle", fill=MUTED)
    return s.save("fig06-contract-vs-helper")


def fig07():
    hs = load("helper_screen_summary.json")
    rows = [r for r in read_helpers() if r["jobs"] == hs["pooled_filter"]["jobs"]]
    proved = [float(r["call_wall_s"]) for r in rows if r["outcome"] == "proved"]
    refuted = [float(r["call_wall_s"]) for r in rows if r["outcome"] == "refuted"]
    pending = [float(r["call_wall_s"]) for r in rows if r["outcome"] == "pending"]
    limit = hs["screen_limit_s"]
    lo, hi, f = 5.0, 80.0, 1.1
    edges = [lo]
    while edges[-1] < hi:
        edges.append(edges[-1] * f)
    counts = [sum(1 for v in proved if a <= v < b) for a, b in zip(edges, edges[1:])]
    s = SVG(1000, 540)
    x0, x1, yt, yb = 100, 960, 60, 420
    xs = Log(lo, edges[-1], x0, x1)
    top = max(counts)
    ymax = int(math.ceil(top / 20.0) * 20)
    ys = Lin(0, ymax, yb, yt)
    y_axis(s, ys, list(range(0, ymax + 1, 20)), x0, x1, label="Helpers proved (count)", label_x=40)
    x_axis(s, xs, [5, 6, 7, 8, 10, 15, 20, 30, 40, 60], yb, yt,
           label="Direct proof time per helper (s, call wall time incl. Jasper start-up; log scale)", grid=False)
    for (a, b), c in zip(zip(edges, edges[1:]), counts):
        if c:
            s.rect(xs(a) + 1, ys(c), xs(b) - xs(a) - 2, yb - ys(c), fill=ARM["BH"], stroke=ARM["BH"], sw=1)
            if True:
                s.text((xs(a) + xs(b)) / 2, ys(c) - 6, f"{c}", size=14, anchor="middle")
    med = statistics.median(proved)
    s.line(xs(med), ys(top) + 3, xs(med), yb, stroke="#333333", sw=1.6, dash="4 4")
    s.line(xs(med), ys(top * 0.8), xs(7.3), ys(top * 0.8), stroke="#333333", sw=1.2)
    s.text(xs(7.3) + 6, ys(top * 0.8) + 5, f"median {med:.1f} s", size=15)
    s.line(xs(limit), yt, xs(limit), yb, stroke=NOTPROVED, sw=2.4, dash="9 5")
    s.text(xs(limit) - 8, yt + 14, f"{limit} s screen limit", size=15, anchor="end", fill=NOTPROVED)
    for v in pending:
        marker_shape(s, "x", xs(v), yb - 14, NOTPROVED, r=7)
    s.text(xs(limit) - 8, yt + 82, f"{len(pending)} of {len(rows)} undecided at {limit} s (x)", size=16,
           anchor="end", fill=NOTPROVED, weight="bold")
    s.text(xs(limit) - 8, yt + 106, f"{len(refuted)} refuted (counterexample, {min(refuted):.1f}–{max(refuted):.1f} s), "
           f"{len(proved)} proved", size=15, anchor="end", fill=MUTED)
    s.text(xs(limit) - 8, yt + 128, f"(direct proof on the full design, {hs['expected']['global_cells']} runs, 8 engine jobs)",
           size=14, anchor="end", fill=MUTED)
    return s.save("fig07-rq1b-helper-proof-times")


def fig08():
    t = load("final_cut_vs_full.json")
    rows = [r for r in t["rows"] if None not in r["pc_full"] + r["pc_cut"]]
    rows.sort(key=lambda r: -statistics.mean(r["pc_full"]))
    rh = 34
    x0, x1, yt = 110, 800, 80
    yb = yt + rh * len(rows)
    s = SVG(1000, yb + 116)
    xs = Log(1, 2000, x0, x1)
    ticks = [1, 2, 5, 10, 20, 50, 100, 200, 500, 1000, 2000]
    x_axis(s, xs, ticks, yb, yt, label="PC final-proof time (s, log scale)")
    vlab = {"cut_both": "cut faster ×2", "mixed": "mixed", "full_both": "full faster ×2"}
    s.text(830, yt - 12, "per set", size=15, fill=MUTED, weight="bold")
    for i, r in enumerate(rows):
        y = yt + rh * (i + 0.5)
        if i % 2 == 0:
            s.rect(x0 - 100, y - rh / 2, 990 - x0 + 100, rh, fill="#F6F6F6", opacity=1)
        s.text(x0 - 12, y + 5.5, r["set"], size=16, anchor="end", family=MONO)
        for key, color, shape, dy in (("pc_full", FULL, "circle", -6), ("pc_cut", CUT, "diamond", 6)):
            a, b = r[key]
            s.line(xs(a), y + dy, xs(b), y + dy, stroke=color, sw=2.6)
            for v in (a, b):
                marker_shape(s, shape, xs(v), y + dy, color, r=5.5, sw=2)
        v = r["pc_verdict"]
        s.text(830, y + 5.5, vlab[v], size=15, fill=INK if v == "cut_both" else NOTPROVED,
               weight="normal" if v == "cut_both" else "bold")
    # re-draw axis grid lines beneath? (stripes drawn over grid; draw light ticks on top)
    for tk in ticks:
        s.line(xs(tk), yt, xs(tk), yb, stroke="#d0d0d0", sw=0.8, dash="2 4")
    legend_row(s, x0, 30, [
        (lambda x, y: (s.line(x, y, x + 22, y, stroke=FULL, sw=2.6), marker_shape(s, "circle", x, y, FULL, r=5.5, sw=2),
                       marker_shape(s, "circle", x + 22, y, FULL, r=5.5, sw=2)), "full design (two measurements)"),
        (lambda x, y: (s.line(x, y, x + 22, y, stroke=CUT, sw=2.6), marker_shape(s, "diamond", x, y, CUT, r=5.5, sw=2),
                       marker_shape(s, "diamond", x + 22, y, CUT, r=5.5, sw=2)), "Cut 1 with contract (two measurements)"),
    ], size=16, gap=40)
    nb = sum(r["pc_verdict"] == "cut_both" for r in rows)
    nm = sum(r["pc_verdict"] == "mixed" for r in rows)
    nf = sum(r["pc_verdict"] == "full_both" for r in rows)
    s.text(x0 - 100, yb + 76, f"{len(rows)} helper sets with PC proved in all four measurements: cut faster in both {nb}, "
           f"mixed {nm}, full design faster in both {nf}.\nSame helpers in both places; each place measured twice "
           "(original run and rerun).", size=15, fill=MUTED)
    return s.save("fig08-rq1c-final-cut-vs-full")


def fig09():
    t = load("m3_clock_vs_added.json")
    rows = [r for r in t["rows"] if r["m3_clock"] is not None and r["bh"] is not None]
    thr = t["noise_threshold_s"]
    s = SVG(1000, 760)
    x0, x1, yt, yb = 100, 700, 40, 640
    xs = Lin(0, 1800, x0, x1)
    ys = Lin(0, 1800, yb, yt)
    ticks = list(range(0, 1801, 300))
    # band
    band = [(xs(0), ys(thr)), (xs(1800 - thr), ys(1800)), (xs(1800), ys(1800)), (xs(1800), ys(1800 - thr)),
            (xs(thr), ys(0)), (xs(0), ys(0))]
    s.poly(band, fill="#E9E9E9")
    y_axis(s, ys, ticks, x0, x1, label="M3: PC proved at (s)", label_x=36)
    x_axis(s, xs, ticks, yb, yt, label="BH: PC proved at (s, case clock)")
    s.line(xs(0), ys(0), xs(1800), ys(1800), stroke="#333333", sw=1.6, dash="6 4")
    s.text(xs(110), ys(190), "y = x", size=15, fill=MUTED, rotate=-45)
    s.text(xs(1000), ys(1130), f"within ±{thr} s: not a ranking", size=15, anchor="middle", fill=MUTED,
           rotate=-45)
    s.text(xs(1780), ys(90), "below the diagonal: M3 earlier", size=15, anchor="end", fill=INK, italic=True)
    s.text(xs(30), ys(1720), "above: BH earlier", size=15, fill=INK, italic=True)
    col = ARM["M3"]
    for r in rows:
        s.line(xs(r["bh"]), ys(r["m3_clock"]), xs(r["bh"]), ys(r["m3_added"]), stroke="#9CCFBF", sw=1.6)
    for r in rows:
        marker_shape(s, "square", xs(r["bh"]), ys(r["m3_added"]), col, r=6, filled=False, sw=2.4)
        marker_shape(s, "circle", xs(r["bh"]), ys(r["m3_clock"]), col, r=7, filled=True, sw=2)
    # label points outside the band
    labelled = [(r, key) for r in rows for key in ("m3_clock", "m3_added") if abs(r["bh"] - r[key]) >= thr]
    for r, key in labelled:
        d = r["bh"] - r[key]
        crowded = any(0 < o["bh"] - r["bh"] <= 300 and abs(o[k] - r[key]) < 100 for o, k in labelled)
        if crowded:
            s.text(xs(r["bh"]) - 12, ys(r[key]) + 5, f"{r['draw']} ({d:+,})", size=14, fill=INK, anchor="end")
        else:
            s.text(xs(r["bh"]) + 12, ys(r[key]) + 5, f"{r['draw']} ({d:+,})", size=14, fill=INK)
    # legend
    lx = 730
    marker_shape(s, "circle", lx + 10, 80, col, r=7)
    s.text(lx + 28, 86, "M3 clock time", size=16)
    marker_shape(s, "square", lx + 10, 116, col, r=6, filled=False)
    s.text(lx + 28, 122, "M3 work time added", size=16)
    s.text(lx + 28, 142, "(clock + contract job C)", size=14, fill=MUTED)
    s.rect(lx, 166, 22, 16, fill="#E9E9E9")
    s.text(lx + 28, 180, f"difference under {thr} s", size=16)
    s.text(lx, 230, f"{len(rows)} draws with PC proved\nby both (table 2-2).\nLabels: BH − M3 (s) for\npoints outside the band.",
           size=15, fill=MUTED)
    nb_c = sum(1 for r in rows if r["bh"] - r["m3_clock"] >= thr)
    nl_c = sum(1 for r in rows if r["m3_clock"] - r["bh"] >= thr)
    nb_a = sum(1 for r in rows if r["bh"] - r["m3_added"] >= thr)
    nl_a = sum(1 for r in rows if r["m3_added"] - r["bh"] >= thr)
    s.text(lx, 360, f"Clock: M3 clearly earlier {nb_c},\nclearly later {nl_c}.\nAdded: clearly earlier {nb_a},\n"
           f"clearly later {nl_a}.", size=15, fill=INK)
    return s.save("fig09-rq1c-m3-vs-bh")


def fig10():
    t = load("round_cap.json")
    rows = t["rows"]
    s = SVG(1000, 600)
    x0, x1, yt, yb = 100, 980, 120, 440
    lane = 80
    ys = Lin(0, 1800, yb, yt)
    y_axis(s, ys, list(range(0, 1801, 300)), x0, x1, label="M1: PC proved at (s, case clock)", label_x=36)
    s.rect(x0, lane - 22, x1 - x0, 44, fill="#FBEAEA", stroke="#E3B5B5", sw=1)
    s.text(x0 - 9, lane + 5, "not proved", size=15, anchor="end", fill=NOTPROVED, weight="bold")
    gw = (x1 - x0) / len(rows)
    col = ARM["M1"]

    def ypos(v):
        return lane if v is None else ys(v)

    for i, r in enumerate(rows):
        cx = x0 + gw * (i + 0.5)
        xa, xb = cx - 16, cx + 16
        s.line(xa, ypos(r["cap2_pc"]), xb, ypos(r["cap4_pc"]), stroke="#B07A00", sw=2)
        marker_shape(s, "circle", xa, ypos(r["cap2_pc"]), col, r=8, filled=False, sw=2.6)
        marker_shape(s, "triangle", xb, ypos(r["cap4_pc"]), col, r=8, filled=True, sw=2)
        s.text(cx, yb + 26, r["cell"], size=16, anchor="middle", weight="bold")
        s.text(cx, yb + 48, f"cap 4: {r['cap4_rounds']} rounds", size=14, anchor="middle", fill=MUTED)
        if i % 2 == 1 and i < len(rows) - 1:
            s.line(x0 + gw * (i + 1), lane - 22, x0 + gw * (i + 1), yb + 52, stroke="#CCCCCC", sw=1)
    s.line(x0, yb, x1, yb, stroke=AXIS, sw=1.2)
    marker_shape(s, "circle", x0 + 10, 24, col, r=8, filled=False, sw=2.6)
    s.text(x0 + 28, 30, "cap 2 rounds (stock M1, main table)", size=16)
    marker_shape(s, "triangle", x0 + 400, 24, col, r=8)
    s.text(x0 + 418, 30, "cap 4 rounds", size=16)
    s.text(x0, 530, "Cut 1, 1,800 s. Cap-2 and cap-4 draws are independent; they are paired by draw number only "
                    "for display.", size=14, fill=MUTED)
    return s.save("fig10-rq2-rounds")


def fig11():
    s = SVG(1000, 450)
    x0, cw = 190, 125
    n = 6
    sigs = [("clk", 60), ("i_rreq", 140), ("o_ready", 250), ("o_rdata0", 350)]
    hi_, lo_ = -22, 22
    for name, y in sigs:
        s.text(x0 - 20, y + 6, name, size=18, anchor="end", family=MONO, weight="bold")
    for k in range(n + 1):
        x = x0 + cw * k
        s.line(x, 28, x, 385, stroke="#CCCCCC", sw=1, dash="4 4")
    for k in range(n):
        lab = "t" if k == 0 else f"t+{k}"
        s.text(x0 + cw * (k + 0.5), 415, lab, size=17, anchor="middle", family=MONO)
    s.text(x0 - 20, 415, "cycle", size=16, anchor="end", fill=MUTED)
    # clock
    y = sigs[0][1]
    d = f"M{x0},{y + lo_}"
    for k in range(n):
        xa = x0 + cw * k
        d += f" L{xa},{y + hi_} L{xa + cw / 2},{y + hi_} L{xa + cw / 2},{y + lo_} L{xa + cw},{y + lo_}"
    s.path(d, stroke="#333333", sw=2.4)

    def pulse(y, k0, k1, color):
        xa, xb = x0 + cw * k0, x0 + cw * k1
        dd = f"M{x0},{y + lo_} L{xa},{y + lo_} L{xa},{y + hi_} L{xb},{y + hi_} L{xb},{y + lo_} L{x0 + cw * n},{y + lo_}"
        s.path(dd, stroke=color, sw=3)

    pulse(sigs[1][1], 0, 1, "#333333")
    pulse(sigs[2][1], 2, 3, CUT2)
    # data bus
    y = sigs[3][1]
    e = 8

    def seg(k0, k1, label, fill, color):
        xa, xb = x0 + cw * k0, x0 + cw * k1
        s.poly([(xa, y), (xa + e, y + hi_), (xb - e, y + hi_), (xb, y), (xb - e, y + lo_), (xa + e, y + lo_)],
               fill=fill, stroke=color, sw=2.4)
        s.text((xa + xb) / 2, y + 6, label, size=16, anchor="middle", fill=INK)

    seg(0, 3, "no data yet", "#EFEFEF", "#888888")
    seg(3, 4, "bit 0", "#EADCF0", CUT2)
    seg(4, 5, "bit 1", "#EADCF0", CUT2)
    seg(5, 6, "bit 2 …", "#EADCF0", CUT2)
    # annotations
    ya = (sigs[1][1] + sigs[2][1]) / 2 + 4
    s.line(x0 + 2, ya, x0 + cw * 2 - 2, ya, stroke=MUTED, sw=1.6, arrow=True, start_arrow=True)
    s.text(x0 + cw, ya - 8, "2 cycles from request to ready", size=15, anchor="middle", fill=MUTED)
    s.text(x0 + cw * 3 + 6, sigs[3][1] - 32, "then one data bit per cycle", size=15, fill=MUTED)
    return s.save("fig11-rq3-read-timing")


def fig12():
    t = load("cut2.json")["contract_cost"]
    rows = t["rows"]
    budget = t["budget_s"]
    s = SVG(1000, 600)
    x0, x1, yt, yb = 100, 980, 140, 470
    lane = 92
    ys = Lin(0, 2200, yb, yt)
    y_axis(s, ys, list(range(0, 2201, 400)), x0, x1, label="Time to a complete contract (s)", label_x=36)
    s.rect(x0, lane - 22, x1 - x0, 44, fill="#FBEAEA", stroke="#E3B5B5", sw=1)
    s.text(x0 - 9, lane - 2, "did not", size=14, anchor="end", fill=NOTPROVED, weight="bold")
    s.text(x0 - 9, lane + 15, "complete", size=14, anchor="end", fill=NOTPROVED, weight="bold")
    s.line(x0, ys(budget), x1, ys(budget), stroke=NOTPROVED, sw=2, dash="9 5")
    s.text(x1 - 4, ys(budget) - 8, f"{budget:,} s case budget", size=15, anchor="end", fill=NOTPROVED)
    gw = (x1 - x0) / len(rows)
    bw = 34
    for i, r in enumerate(rows):
        cx = x0 + gw * (i + 0.5)
        for k, v in enumerate(r["cut1_s"]):
            bx = cx - 2 * bw - 8 + k * (bw + 2)
            s.rect(bx, ys(v), bw, yb - ys(v), fill=CUT, stroke=CUT, sw=1.5)
            s.text(bx + bw / 2, ys(v) - 6, fmt(v), size=13, anchor="middle")
        bx = cx + 12
        if r["cut2_s"] is None:
            s.rect(bx, lane - 14, bw + 10, 28, fill=s.hatch(CUT2, width=3, spacing=8), stroke=CUT2, sw=2)
            s.text(bx + bw / 2 + 5, lane + 36, f"{r['cut2_rounds']} rounds", size=13, anchor="middle", fill=CUT2,
                   weight="bold")
        else:
            v = r["cut2_s"]
            s.rect(bx, ys(v), bw + 10, yb - ys(v), fill=s.hatch(CUT2, width=3, spacing=8), stroke=CUT2, sw=2)
            s.text(bx + bw / 2 + 5, ys(v) - 24, fmt(v), size=13, anchor="middle", weight="bold")
            s.text(bx + bw / 2 + 5, ys(v) - 8, f"{r['cut2_rounds']} rounds", size=13, anchor="middle", fill=CUT2)
        s.text(cx, yb + 26, r["case"], size=16, anchor="middle", weight="bold")
    s.line(x0, yb, x1, yb, stroke=AXIS, sw=1.2)
    s.rect(x0, 16, 26, 18, fill=CUT, stroke=CUT)
    s.text(x0 + 34, 31, "Cut 1 (rf_ram): one round; draws 1 and 2 (contract job in M3)", size=15)
    s.rect(x0, 44, 26, 18, fill=s.hatch(CUT2, width=3, spacing=8), stroke=CUT2, sw=2)
    s.text(x0 + 34, 59, "Cut 2 (rf_ram_if): rounds to a clean cut, one draw (ten-round diagnostic, 3,600 s window)",
           size=15)
    s.text(x0, 540, "Cut 2 times come from an uncredited diagnostic with a 3,600 s window; "
                    "in the timed 1,800 s cells the round cap was 4.", size=14, fill=MUTED)
    return s.save("fig12-rq3-contract-cost")


def fig13():
    main = load("main_table.json")
    pc = proved_counts(main)
    c2 = load("cut2.json")["proved_by_cut"]
    s = SVG(1000, 520)
    x0, x1, yt, yb = 100, 980, 80, 400
    ys = Lin(0, 18, yb, yt)
    y_axis(s, ys, list(range(0, 19, 3)), x0, x1, label="Properties proved (of 18)", label_x=36)
    gw = (x1 - x0) / 2
    bw = 90
    for g, arm in enumerate(("BC", "M1")):
        cx = x0 + gw * (g + 0.5)
        cut2 = sum(v is not None for r in c2["cut2_rows"] for v in r[arm])
        bars = [(pc[arm][0], "Cut 1\ndraw 1", ARM[arm]), (pc[arm][1], "Cut 1\ndraw 2", ARM[arm]),
                (cut2, "Cut 2, reused\ncontract (1 draw)", s.hatch(ARM[arm], width=3.4, spacing=8))]
        for k, (v, lab, fill) in enumerate(bars):
            bx = cx - 1.5 * bw - 14 + k * (bw + 14)
            s.rect(bx, ys(v), bw, yb - ys(v), fill=fill, stroke=ARM[arm], sw=2)
            s.text(bx + bw / 2, ys(v) - 8, f"{v}", size=18, anchor="middle", weight="bold")
            s.text(bx + bw / 2, yb + 22, lab, size=14, anchor="middle", fill=MUTED)
        s.text(cx, yb + 76, ARM_LABEL[arm], size=20, anchor="middle", weight="bold")
    s.line(x0, yb, x1, yb, stroke=AXIS, sw=1.2)
    s.rect(x0 + 300, 22, 30, 20, fill="#777777", stroke="#777777", sw=2)
    s.text(x0 + 340, 38, "Cut 1 (rf_ram)", size=16)
    s.rect(x0 + 500, 22, 30, 20, fill=s.hatch("#777777", width=3.4, spacing=8), stroke="#777777", sw=2)
    s.text(x0 + 540, 38, "Cut 2 (rf_ram_if)", size=16)
    return s.save("fig13-rq3-proved-by-cut")


def fig14():
    t = load("cut2.json")["three_places"]
    rows = t["rows"]
    s = SVG(1000, 560)
    x0, x1, yt, yb = 100, 980, 110, 450
    ys = Lin(0, 1800, yb, yt)
    y_axis(s, ys, list(range(0, 1801, 300)), x0, x1, label="PC proved at (s, case clock)", label_x=36)
    gw = (x1 - x0) / len(rows)
    bw = 46
    series = [("BH", "BH (full design)", ARM["BH"], ARM["BH"]),
              ("M3_cut1", "M3 at Cut 1 (rf_ram)", ARM["M3"], ARM["M3"]),
              ("M3_cut2", "M3 at Cut 2 (rf_ram_if)", s.hatch(ARM["M3"], width=3.4, spacing=8), ARM["M3"])]
    for i, r in enumerate(rows):
        cx = x0 + gw * (i + 0.5)
        for k, (key, _, fill, stroke) in enumerate(series):
            v = r[key]
            bx = cx - 1.5 * bw - 4 + k * (bw + 4)
            if v is None:
                s.text(bx + bw / 2, yb - 8, "not proved", size=12, anchor="middle", fill=NOTPROVED, rotate=-90)
                continue
            s.rect(bx, ys(v), bw, yb - ys(v), fill=fill, stroke=stroke, sw=2)
            s.text(bx + bw / 2, ys(v) - 7, fmt(v), size=13, anchor="middle")
        s.text(cx, yb + 28, r["case"], size=17, anchor="middle", weight="bold")
    s.line(x0, yb, x1, yb, stroke=AXIS, sw=1.2)
    lx = x0
    for key, lab, fill, stroke in series:
        s.rect(lx, 22, 28, 20, fill=fill, stroke=stroke, sw=2)
        s.text(lx + 36, 38, lab, size=16)
        lx += 36 + len(lab) * 16 * 0.55 + 34
    s.text(x0, 70, f"Same global helpers in all three finals (fresh draw). Differences under {t['noise_threshold_s']} s "
                   "are within run-to-run noise.", size=15, fill=MUTED)
    s.text(x0, 512, "Cases where all three finals ran and PC was proved at both cuts.", size=14, fill=MUTED)
    return s.save("fig14-rq3-three-places")


# =================================================================== comparison diagrams (cmp-*)
# Same three-block architecture as fig01 in both panels; only the differing element is highlighted.
HELPER_COL = "#1B7F5B"
HELPER_TINT = "#E3F3EC"
HILITE = "#FFC20A"
NEUTRAL_SIG = "#6A6A6A"
CMP_W, CMP_H = 1640, 750
PANEL_W = 760
# block x-ranges relative to the panel origin
BLK = {"cpu": (20, 200), "rf_ram_if": (330, 500), "rf_ram": (630, 760)}
BY0, BY1 = 150, 345
Y_FWD, Y_BACK = 205, 300
TAG_Y = 400


def halo(s, x, y, w, h, rx=10):
    s.rect(x - 7, y - 7, w + 14, h + 14, fill="none", stroke=HILITE, sw=8, rx=rx + 6)


def cmp_block(s, ox, name, abstracted, sub, hl):
    x0, x1 = BLK[name]
    x0, x1 = ox + x0, ox + x1
    if hl:
        halo(s, x0, BY0, x1 - x0, BY1 - BY0)
    if abstracted:
        s.rect(x0, BY0, x1 - x0, BY1 - BY0, fill=s.hatch(abstracted, spacing=12, width=2.2), stroke=abstracted,
               sw=3, dash="10 6", rx=8)
        s.rect(x0 + 8, BY0 + 52, x1 - x0 - 16, 96, fill="#ffffff", stroke="none", rx=6)
        s.text((x0 + x1) / 2, BY0 + 80, name, size=19, anchor="middle", weight="bold", family=MONO, fill=abstracted)
        s.text((x0 + x1) / 2, BY0 + 106, "abstracted\n(outputs free)", size=15, anchor="middle", fill=abstracted,
               weight="bold")
    else:
        s.rect(x0, BY0, x1 - x0, BY1 - BY0, fill="#F7F7F7", stroke="#333333", sw=2.4, rx=8)
        s.text((x0 + x1) / 2, BY0 + 88, name, size=19, anchor="middle", weight="bold", family=MONO)
        s.text((x0 + x1) / 2, BY0 + 116, sub, size=15, anchor="middle", fill=MUTED)


def cmp_tag(s, x, y, w, h, text, fill, stroke, hl=False, dash=None, size=16, title=None, color=INK):
    if hl:
        halo(s, x, y, w, h)
    s.rect(x, y, w, h, fill=fill, stroke=stroke, sw=2.6, rx=10, dash=dash)
    lines = text.split("\n")
    ty = y + 26
    if title:
        s.text(x + 14, ty, title, size=size + 1, weight="bold", fill=color)
        ty += size * 1.35
    s.text(x + 14, ty, text, size=size, fill=color)


def cmp_panel(s, ox, p):
    """p: dict with title, final, cut (None | 'cut1' | 'cut2'), contract (text) , contract_hl,
    contract_word, helpers (None | text), helpers_title, helpers_hl, ghost_helpers, sidestep, info, hl (set)"""
    hl = p.get("hl", set())
    s.rect(ox - 12, 18, PANEL_W + 24, 525, fill="#ffffff", stroke="#C8C8C8", sw=1.5, rx=14)
    s.text(ox + 8, 56, p["title"], size=26, weight="bold")
    s.text(ox + 8, 90, (p["final_line"] if "final_line" in p else "final proof on: " + p["final"]), size=18, fill=MUTED)
    cut = p.get("cut")
    abst = {"cpu": None, "rf_ram_if": None, "rf_ram": None}
    if cut == "cut1":
        abst["rf_ram"] = CUT
    elif cut == "cut2":
        abst["rf_ram_if"] = CUT2
        abst["rf_ram"] = CUT2
    subs = {"cpu": "decode, ALU,\nPC", "rf_ram_if": "adapter,\n11 registers", "rf_ram": "576 words"}
    # signals (drawn first, blocks on top of the arrow ends)
    def sig(xa, xb, y, label, color, sw=2.4, dash=None):
        s.line(ox + xa, y, ox + xb, y, stroke=color, sw=sw, dash=dash, arrow=True)
        lines = label.split("\n")
        s.text(ox + (xa + xb) / 2, y - 10 - (len(lines) - 1) * 17, label, size=14, anchor="middle", family=MONO,
               fill=INK if color == NEUTRAL_SIG else color, weight="normal" if color == NEUTRAL_SIG else "bold", lh=1.2)
    # cpu <-> rf_ram_if
    sig(202, 328, Y_FWD, "requests", NEUTRAL_SIG)
    if cut == "cut2":
        sig(328, 202, Y_BACK, "o_ready,\no_rdata0/1", CUT2, sw=3.6)
    else:
        sig(328, 202, Y_BACK, "ready,\nread data", NEUTRAL_SIG)
    # rf_ram_if <-> rf_ram
    if cut == "cut2":
        sig(502, 628, Y_FWD, "addr, en,\nwdata", "#B9A3C9", sw=2)
        sig(628, 502, Y_BACK, "o_rdata", "#B9A3C9", sw=2)
    else:
        sig(502, 628, Y_FWD, "addr, en,\nwdata", NEUTRAL_SIG)
        sig(628, 502, Y_BACK, "o_rdata", CUT if cut == "cut1" else NEUTRAL_SIG, sw=3.6 if cut == "cut1" else 2.4)
    if "freed" in hl:
        if cut == "cut2":
            halo(s, ox + 210, Y_BACK - 50, 112, 58, rx=6)
    for name in ("cpu", "rf_ram_if", "rf_ram"):
        cmp_block(s, ox, name, abst[name], subs[name], name in hl)
    # helpers (cpu side)
    hx, hw = ox + 0, 300
    if p.get("helpers"):
        h = p.get("helpers_h", 104)
        cmp_tag(s, hx, TAG_Y, hw, h, p["helpers"], HELPER_TINT, HELPER_COL, hl="helpers" in hl,
                title=p.get("helpers_title"), color="#0F4D36")
        s.line(ox + 110, TAG_Y - 4, ox + 110, BY1 + 6, stroke=HELPER_COL, sw=2.6, arrow=True)
        if p.get("same_h"):
            bx = hx + hw - 92
            s.rect(bx, TAG_Y - 16, 84, 30, fill=HELPER_COL, stroke=HELPER_COL, rx=15)
            s.text(bx + 42, TAG_Y + 5, "same H", size=16, anchor="middle", fill="#ffffff", weight="bold")
    elif p.get("ghost_helpers"):
        cmp_tag(s, hx, TAG_Y, hw, 70, p["ghost_helpers"], "#ffffff", "#BBBBBB", dash="6 6", color="#999999")
    # contract / side step / info (right side)
    cx, cw = ox + 360, 400
    if p.get("contract"):
        col = CUT2 if cut == "cut2" else CUT
        h = p.get("contract_h", 96)
        cmp_tag(s, cx, TAG_Y, cw, h, p["contract"], "#ffffff", col, hl="contract" in hl,
                title=p.get("contract_title", "contract C assumed here"), color=INK)
        if cut == "cut2":
            s.line(cx + 20, TAG_Y - 4, ox + 265, Y_BACK + 8, stroke=col, sw=2.6, arrow=True)
        else:
            s.line(ox + 565, TAG_Y - 4, ox + 565, Y_BACK + 8, stroke=col, sw=2.6, arrow=True)
    if p.get("sidestep"):
        cmp_tag(s, cx, TAG_Y, cw, 150, p["sidestep"], "#F2F2F2", "#8A8A8A", hl="sidestep" in hl, dash="9 6",
                title=p.get("sidestep_title"), color="#555555")
    if p.get("info"):
        cmp_tag(s, ox, TAG_Y, PANEL_W, p.get("info_h", 150), p["info"], "#ffffff", "#999999", hl="info" in hl,
                title=p.get("info_title"), color=INK)


def cmp_legend(s, y, caption):
    s.text(CMP_W / 2, y, "Difference: " + caption, size=21, anchor="middle", weight="bold")
    y += 52 + 26 * caption.count("\n")
    x = 40
    items = []

    def b_model(x, y):
        s.rect(x, y - 15, 44, 30, fill="#F7F7F7", stroke="#333333", sw=2.2, rx=5)

    def b_c1(x, y):
        s.rect(x, y - 15, 44, 30, fill=s.hatch(CUT, spacing=12, width=2.2), stroke=CUT, sw=2.5, dash="7 4", rx=5)

    def b_c2(x, y):
        s.rect(x, y - 15, 44, 30, fill=s.hatch(CUT2, spacing=12, width=2.2), stroke=CUT2, sw=2.5, dash="7 4", rx=5)

    def b_c(x, y):
        s.rect(x, y - 15, 44, 30, fill="#ffffff", stroke=CUT, sw=2.5, rx=7)
        s.text(x + 22, y + 6, "C", size=16, anchor="middle", weight="bold")

    def b_h(x, y):
        s.rect(x, y - 15, 44, 30, fill=HELPER_TINT, stroke=HELPER_COL, sw=2.5, rx=7)
        s.text(x + 22, y + 6, "H", size=16, anchor="middle", weight="bold", fill="#0F4D36")

    def b_hl(x, y):
        s.rect(x + 2, y - 13, 40, 26, fill="none", stroke=HILITE, sw=7, rx=8)

    rows = [[(b_model, "module in the proof model"), (b_c1, "Cut 1: abstracted (outputs free)"),
             (b_c2, "Cut 2: abstracted (outputs free)")],
            [(b_c, "contract C (interface law)"), (b_h, "helpers H (invariants)"),
             (b_hl, "differs between the two panels")]]
    for r, row in enumerate(rows):
        x = 40
        for draw, lab in row:
            draw(x, y + r * 42)
            s.text(x + 56, y + r * 42 + 6, lab, size=17)
            x += 540


H_GLOBAL = "learned from CTIs of\nthe full design"
H_LOCAL = "learned from CTIs of\nthis cut model"


def cmp_figure(name, left, right, caption):
    s = SVG(CMP_W, CMP_H)
    cmp_panel(s, 30, left)
    cmp_panel(s, 30 + PANEL_W + 60, right)
    cmp_legend(s, 592, caption)
    return s.save(name)


def cmp_bc_vs_m1():
    base = dict(final="cut model (Cut 1)", cut="cut1", contract="x0 reads zero (on o_rdata)", contract_h=80)
    left = dict(base, title="BC", ghost_helpers="no helpers")
    right = dict(base, title="M1", helpers=H_LOCAL, helpers_title="local helpers H", hl={"helpers"})
    return cmp_figure("cmp-bc-vs-m1", left, right, "M1 adds helpers learned from CTIs of the cut model")


def cmp_bh_vs_m2():
    hel = H_GLOBAL + "\neach helper is proved\ndirectly on the full design"
    base = dict(final="full design", helpers=hel, helpers_title="global helpers H", helpers_h=150)
    left = dict(base, title="BH")
    right = dict(base, title="M2", hl={"sidestep"},
                 sidestep="only if a helper cannot be\nproved directly: cut rf_ram\n+ contract to prove that helper\n"
                          "triggered in 1 of 47 runs",
                 sidestep_title="side step (conditional)")
    return cmp_figure("cmp-bh-vs-m2", left, right, "M2 adds a cut step that almost never triggers; in practice M2 = BH")


def cmp_bh_vs_m3():
    left = dict(title="BH", final="full design", helpers=H_GLOBAL, helpers_title="global helpers H", same_h=True)
    right = dict(title="M3", final="cut model (Cut 1)", cut="cut1", helpers=H_GLOBAL, helpers_title="global helpers H",
                 same_h=True, contract="x0 reads zero (on o_rdata)", contract_title="contract C added here",
                 contract_h=80, hl={"rf_ram", "contract"})
    return cmp_figure("cmp-bh-vs-m3", left, right,
                      "M3 proves the property on the cut model: one module omitted, one contract added; helpers identical")


def cmp_cut1_vs_cut2():
    left = dict(title="Cut 1 (at rf_ram)", final_line="proof model: cpu + rf_ram_if", cut="cut1",
                info="removed: rf_ram, 576 memory words\nfreed: o_rdata (2 bits)\ncontract: 1 law (x0 reads zero)",
                info_title="what the cut changes", info_h=150)
    right = dict(title="Cut 2 (at rf_ram_if)", final_line="proof model: cpu only", cut="cut2", hl={"freed", "info"},
                 info="removed: rf_ram + the adapter's 11 registers\n"
                      "freed: o_ready, o_rdata0, o_rdata1 toward the cpu (27 bits in all)\n"
                      "contract: handshake timing, data timing, x0;\nabout 10 laws learned (4 minimum)",
                 info_title="what the cut changes", info_h=150)
    return cmp_figure("cmp-cut1-vs-cut2", left, right,
                      "Cut 2 removes little more logic but frees behaviour the cpu depends on almost entirely")


def cmp_cut_vs_full_with_c():
    left = dict(title="M3", final="cut model (Cut 1)", cut="cut1", helpers=H_GLOBAL, helpers_title="global helpers H",
                contract="x0 reads zero (on o_rdata)", contract_h=80)
    right = dict(title="Full design + C + H", final="full design", helpers=H_GLOBAL, helpers_title="global helpers H",
                 contract="x0 reads zero (proved on rf_ram)", contract_title="contract C kept as an extra proved fact",
                 contract_h=80, hl={"rf_ram"})
    return cmp_figure("cmp-cut-vs-full-with-c", left, right,
                      "nothing is abstracted, so no false counterexamples and the contract need not be complete;\n"
                      "the memory is back in the model")


FIGS = [fig01, fig02, fig03, fig04, fig05, fig06, fig07, fig08, fig09, fig10, fig11, fig12, fig13, fig14]
FIGS += [cmp_bc_vs_m1, cmp_bh_vs_m2, cmp_bh_vs_m3, cmp_cut1_vs_cut2, cmp_cut_vs_full_with_c]


def to_png(svg_path):
    exe = shutil.which("rsvg-convert")
    if not exe:
        return None
    png = svg_path[:-4] + ".png"
    subprocess.run([exe, "-w", "1600", "-b", "white", "-o", png, svg_path], check=True)
    return png


def main():
    cross_check()
    import xml.dom.minidom
    for fn in FIGS:
        p = fn()
        xml.dom.minidom.parse(p)  # must be well-formed XML
        png = to_png(p)
        print("wrote", os.path.basename(p), "+ png" if png else "")


if __name__ == "__main__":
    main()
