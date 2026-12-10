**M1 with at most 2 and at most 4 helper rounds** (each cell: draw 1 / draw 2; seconds on the case clock; "—" = not proved in 1,800 s)

| Case | Row | M1, cap 2 | M1, cap 4 |
|---|---|---|---|
| ADD | RD | 605 / 621 | 885 / 628 |
|  | PC | 876 / 903 | 1,420 / 913 |
|  | Rounds taken | 2 / 2 | 3 / 2 |
|  | Helpers proved | 4 / 4 | 6 / 4 |
|  | Final proof starts | 624 / 641 | 917 / 647 |
| XORI | RD | 617 / 1,146 | 609 / 626 |
|  | PC | 1,080 / 1,752 | 1,204 / 1,249 |
|  | Rounds taken | 2 / 2 | 2 / 2 |
|  | Helpers proved | 4 / 4 | 4 / 3 |
|  | Final proof starts | 636 / 623 | 631 / 644 |
| SW | RD | 157 / 155 | 163 / 159 |
|  | PC | — / — | 894 / — |
|  | Rounds taken | 2 / 2 | 3 / 4 |
|  | Helpers proved | 3 / 4 | 5 / 8 |
|  | Final proof starts | 583 / 583 | none (both settled in learning) / 1,118 |
| BGE | RD | — / — | — / 1,016 |
|  | PC | — / — | — / — |
|  | Rounds taken | 2 / 2 | 4 / 4 |
|  | Helpers proved | 4 / 4 | 7 / 8 |
|  | Final proof starts | 528 / 572 | 1,020 / 1,064 |
| **Proved (of 8)** | | 5 / 5 | 6 / 6 |

Notes.

- Re-derived from the December 2 cell reports under `experiments/boundary-rfram-2026-12-01/stage-{i,o,w}/reports/` (the same cells as the M1 columns of the December 3 report (`report/REPORT.md`), Table 4): cap 2: ADD ri-m1r-add-2 / ro-m1r-add-1; XORI ri-m1r-xori-1 / ro-m1r-xori-1; SW ri-m1r-sw-1 / ro-m1r-sw-1; BGE ri-m1r-bge-1 / ro-m1r-bge-1, cap 4: ADD rw-m1r-add-1 / rw-m1r-add-2; XORI rw-m1r-xori-1 / rw-m1r-xori-2; SW rw-m1r-sw-1 / rw-m1r-sw-2; BGE rw-m1r-bge-1 / rw-m1r-bge-2.
- These runs were already at 8 engine jobs: every learning call of every cell reads `engine_jobs` 8 and no final reports a width problem (checked here). They were not rerun in the all-8 rerun.
- Rounds taken = helper rounds the cell took; helpers proved = helpers certified on the cut (`proved_local`); final proof starts = the dispatch of the cut-model final on the case clock ("none" = both properties were settled during learning). Times are credited offsets on the case clock (`credit.<rd|pc>.offset_seconds`).
- Cross-check of the RD, PC, rounds and helpers rows against Table 4 of the December 3 report (`report/REPORT.md`): XORI RD cap 4: report '609 / 627', records '609 / 626'; SW RD cap 2: report '158 / 155', records '157 / 155'. Where a difference is 1 s, the record's value ends in .48 (e.g. 626.48 s): these differences are consistent with the report having rounded a value already rounded to 0.1 s; this table rounds the record directly (half up).
