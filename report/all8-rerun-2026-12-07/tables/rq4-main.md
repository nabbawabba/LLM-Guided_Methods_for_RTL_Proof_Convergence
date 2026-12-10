**Table 10 (all-8 rerun, six draws). BH alone against BH-S and BH-S+** (draws 22–27; each cell: proved in k of n finished draws · upper median time in seconds on the case clock, an open property counting as later than 1,800 s; "—" = the median draw does not prove it; per-draw times in `rq4-per-draw.md`).

| Case | Prop. | BH alone | BH-S T = 450 | BH-S T = 600 | BH-S+ (C, T = 600) |
|---|---|---|---|---|---|
| ADD | RD | 6/6 · 466 | 6/6 · 499 | 6/6 · 466 | 6/6 · 466 |
| ADD | PC | 6/6 · 1,499 | 6/6 · 504 | 6/6 · 660 | 6/6 · 665 |
| XORI | RD | 6/6 · 475 | 6/6 · 513 | 6/6 · 475 | 6/6 · 475 |
| XORI | PC | 5/6 · 1,556 | 6/6 · 503 | 6/6 · 660 | 6/6 · 665 |
| SRAI | RD | 6/6 · 656 | 6/6 · 612 | 6/6 · 749 | 6/6 · 728 |
| SRAI | PC | 6/6 · 1,729 | 6/6 · 505 | 6/6 · 661 | 6/6 · 669 |
| JALR | RD | 0/6 · — | 6/6 · 522 | 6/6 · 678 | 6/6 · 680 |
| JALR | PC | 6/6 · 284 | 6/6 · 284 | 6/6 · 284 | 6/6 · 284 |
| SW | RD | 6/6 · 69 | 6/6 · 69 | 6/6 · 69 | 6/6 · 69 |
| SW | PC | 4/6 · 867 | 6/6 · 555 | 6/6 · 711 | 6/6 · 712 |
| BGE | RD | 0/6 · — | 0/6 · — | 0/6 · — | 5/6 · 1,035 |
| BGE | PC | 0/6 · — | 0/6 · — | 0/6 · — | 5/6 · 1,035 |
| ANDI | RD | 6/6 · 528 | 6/6 · 499 | 6/6 · 528 | 6/6 · 528 |
| ANDI | PC | 6/6 · 1,185 | 6/6 · 503 | 6/6 · 659 | 6/6 · 663 |
| SB | RD | 6/6 · 69 | 6/6 · 69 | 6/6 · 69 | 6/6 · 69 |
| SB | PC | 5/6 · 452 | 6/6 · 492 | 6/6 · 452 | 6/6 · 452 |
| SLT ‡ | RD | 6/6 · 67 | 6/6 · 67 | 6/6 · 67 | 6/6 · 67 |
| SLT ‡ | PC | 6/6 · 402 | 6/6 · 402 | 6/6 · 402 | 6/6 · 402 |
| **Proved (of 18), draws 22 / 23 / 24 / 25 / 26 / 27** | | 14 / 15 / 14 / 15 / 13 / 15 | 16 / 16 / 16 / 16 / 16 / 16 | 16 / 16 / 16 / 16 / 16 / 16 | 18 / 16 / 18 / 18 / 18 / 18 |
| **Total time of the nine instructions (s), draws 22–27** | | 9,949 / 9,975 / 12,324 / 10,444 / 13,419 / 10,237 | 5,931 / 5,934 / 5,637 / 5,724 / 5,878 / 5,570 | 6,909 / 6,476 / 6,626 / 6,349 / 6,845 / 6,393 | 6,135 / 6,518 / 5,920 / 5,598 / 6,112 / 5,559 |

Notes.

- Source: `experiments/all8-rerun-2026-12-07/stage-2/checks/d<d>-table.md` (per-draw finish tables) and `experiments/all8-rerun-2026-12-07/stage-2/pools/d<d>-p2list.json`, `d<d>-p2list-T450.json`, `d<d>-helpers.json`.
- Finished draws: 22, 23, 24, 25, 26, 27. Pending (no finish table yet): none.
- Draws 25–27 are BH-only draws for RQ4 (no M3); Table 1 uses draws 22–24.
- Upper median: of n values, the (n // 2 + 1)-th smallest (for six draws, the fourth).
- Conditional finals: a property credited in a conditional final (stage `cfinal-bh` or `cfinal-m2`) is credited at its verdict stamp on the case clock, as the stage-2 protocol does for every other final: the final's `branches.<bh|m2>.cfinal.dispatch_t` in the unit's cell.json + (t of the last verdict line of the property − t of the `wrapper_start` line) in `experiments/all8-rerun-2026-12-07/stage-1/global/<unit>/stamps/a8-g-<unit>-cfinal-<bh|m2>.jsonl`. The stage tools stored the call end for these calls; the generator applies the stamp and changes no record. Calls: BH slt-23 PC (`cfinal-bh`): stamp 464.6 s, stored call end 1,783.0 s; BH slt-27 PC (`cfinal-bh`): stamp 420.4 s, stored call end 430.4 s.
- Cells changed from the stage-2 draw tables by that rule (BH-S and BH-S+ use the corrected own BH time when it is <= T, else their stored session or learning time; the summary rows move with the cells): d23 SLT PC BH alone: 1,783 -> 465; d23 SLT PC BH-S T = 600: 682 -> 465; d23 SLT PC BH-S+ (C, T = 600): 705 -> 465; d27 SLT PC BH alone: 430 -> 420; d27 SLT PC BH-S T = 450: 430 -> 420; d27 SLT PC BH-S T = 600: 430 -> 420; d27 SLT PC BH-S+ (C, T = 600): 430 -> 420.
- ‡ SLT in draw 25 is the registered repeat slt-28; the first unit (slt-25) was stopped by the controller at 401.8 s with RD proved (68.0 s) and PC not proved after the first helper round. (registration `registration-slt-28.json`; the replaced unit's records `experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/slt-25/client/cells/a8-g-slt-25` are read only for this note.)
