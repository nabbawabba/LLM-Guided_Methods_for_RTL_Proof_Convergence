# Report figures

Regenerate with `python3 -B make_figures.py` (Python 3 standard library only). The script checks the totals
the report quotes, stops with a list of mismatches if any check fails, writes `<name>.svg`, checks that every
SVG parses as XML, and writes `<name>.png` (1,600 px wide) when `rsvg-convert` is on the PATH.

Sources: the project result notes of 2026-12-02 (called "results" below) and the result notes of each stage under
`boundary-rfram-2026-12-01/`. Both are research notes kept in the project archive, not in this repository.
In sources written before 23:30 PST on December 2, "M2" / "M2-con" means M3.

| Figure | Data file | Source table |
|---|---|---|
| fig01-modules-and-cuts | none (diagram) | results section 5, boundary table (`rf_ram` vs `rf_ram_if`) |
| fig02-methods | none (diagram; "1 of 47 runs" is from `helper_screen_summary.json`'s source) | results section 0 and section 4 (M2 table) |
| fig03-method-grid | none (diagram) | results section 0, method table |
| fig04-rq1-proved-counts | `data/main_table.json` | results table 1-1, row "proved (of 18)" (recomputed from the cells) |
| fig05-rq1-solved-matrix | `data/main_table.json` | results table 1-1 |
| fig06-contract-vs-helper | `data/main_table.json` (bottom line only) | schematic; counts from table 1-1 |
| fig07-rq1b-helper-proof-times | `data/helper_screen_times.csv`, `data/helper_screen_summary.json` | stage AF result notes, appendix (rows with 8 engine jobs; the 20 rows of an earlier stage, D, with 2 jobs are kept in the CSV but not plotted) |
| fig08-rq1c-final-cut-vs-full | `data/final_cut_vs_full.json` | results table 3-3 (PC columns) |
| fig09-rq1c-m3-vs-bh | `data/m3_clock_vs_added.json` | results table 2-2 |
| fig10-rq2-rounds | `data/round_cap.json` | results section 4 batch-cap table = stage W result notes; cap 2 = M1 PC in table 1-1 |
| fig11-rq3-read-timing | none (diagram) | read timing as specified for the report |
| fig12-rq3-contract-cost | `data/cut2.json` → `contract_cost` | Cut 1: C column of table 2-2; Cut 2: stage X result notes, ten-round rcasf table (= table 5-2) |
| fig13-rq3-proved-by-cut | `data/main_table.json`, `data/cut2.json` → `proved_by_cut` | table 1-1 totals; table 5-6 (= stage X reused-contract cells) |
| fig14-rq3-three-places | `data/cut2.json` → `three_places` | table 5-7 (= stage AE result notes) |

Comparison diagrams (no data, drawn on fig01's three-block architecture,
two panels with the same layout, the element that differs outlined in yellow; shared legend):

| Figure | Data file | Compares |
|---|---|---|
| cmp-bc-vs-m1 | none | BC vs M1: local helpers added on the Cut 1 model |
| cmp-bh-vs-m2 | none | BH vs M2: conditional cut side step (triggered in 1 of 47 runs, results section 4 M2 table) |
| cmp-bh-vs-m3 | none | BH vs M3: rf_ram abstracted + contract added, same global helpers |
| cmp-cut1-vs-cut2 | none | Cut 1 vs Cut 2 model (results section 5 boundary table) |
| cmp-cut-vs-full-with-c | none | M3 vs full design + C + H |

The script regenerates all figures; the output is deterministic, so fig01–fig14 come out byte-identical.

Notes on the data:

- Table 2-2 has 15 draws with PC proved by both BH and M3 (draws 1 and 2 of the main table). The prose
  under table 2-2 says 16 and "added: 4 earlier, 12 later"; the table rows give 4 earlier and 11 later.
  Figure 9 plots the 15 rows.
- `final_cut_vs_full.json` carries the source's verdict column (`pc_verdict`). The script recomputes it from
  the times; sw-3's first measurement is a tie at the source's rounding (13 / 13 s) and is counted as the
  source does (cut faster).
- In figure 10 the cap-2 and cap-4 draws are independent; they are paired by draw number for display only.
- Figure 12's Cut 1 bars use the contract-learning time C of the M3 cells (table 2-2) for the six cases that
  also have a Cut 2 diagnostic (154–220 s). SB's C is 81–82 s and is not shown.
