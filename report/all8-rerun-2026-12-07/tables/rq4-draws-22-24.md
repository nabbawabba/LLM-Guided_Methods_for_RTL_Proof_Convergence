**Table 10 (all-8 rerun). BH alone against BH-S and BH-S+** (seconds on the case clock, draws 22 / 23 / 24; "—" = not proved; **bold** = proved only with the pool).

| Case | Prop. | BH alone | BH-S T = 450 | BH-S T = 600 | BH-S+ (C, T = 600) |
|---|---|---|---|---|---|
| ADD | RD | 466 / 447 / 453 | 520 / 447 / 499 | 466 / 447 / 453 | 466 / 447 / 453 |
| ADD | PC | 1,258 / 1,238 / 1,553 | 517 / 534 / 496 | 674 / 695 / 659 | 687 / 699 / 665 |
| XORI | RD | 318 / 508 / 475 | 318 / 550 / 517 | 318 / 508 / 475 | 318 / 508 / 475 |
| XORI | PC | — / 1,556 / 1,493 | **520** / 540 / 496 | **668** / 692 / 660 | **671** / 704 / 665 |
| SRAI | RD | 656 / 594 / 668 | 563 / 599 / 547 | 835 / 594 / 754 | 813 / 594 / 794 |
| SRAI | PC | 885 / 1,776 / 1,729 | 515 / 529 / 499 | 674 / 680 / 661 | 680 / 703 / 669 |
| JALR | RD | — / — / — | **539** / **555** / **514** | **689** / **712** / **678** | **692** / **710** / **680** |
| JALR | PC | 500 / 284 / 293 | 539 / 284 / 293 | 500 / 284 / 293 | 500 / 284 / 293 |
| SW | RD | 69 / 69 / 68 | 69 / 69 / 68 | 69 / 69 / 68 | 69 / 69 / 68 |
| SW | PC | 867 / 484 / — | 575 / 570 / **555** | 736 / 484 / **713** | 733 / 484 / **712** |
| BGE | RD | — / — / — | — / — / — | — / — / — | **1,030** / — / **1,035** |
| BGE | PC | — / — / — | — / — / — | — / — / — | **1,030** / — / **1,035** |
| ANDI | RD | 464 / 296 / 536 | 514 / 296 / 499 | 464 / 296 / 536 | 464 / 296 / 536 |
| ANDI | PC | 707 / 605 / 1,445 | 511 / 534 / 496 | 676 / 696 / 658 | 678 / 702 / 663 |
| SB | RD | 69 / 69 / 69 | 69 / 69 / 69 | 69 / 69 / 69 | 69 / 69 / 69 |
| SB | PC | 452 / 252 / 385 | 521 / 252 / 385 | 452 / 252 / 385 | 452 / 252 / 385 |
| SLT | RD | 67 / 67 / 67 | 67 / 67 / 67 | 67 / 67 / 67 | 67 / 67 / 67 |
| SLT | PC | 380 / 465 / 320 | 380 / 540 / 320 | 380 / 465 / 320 | 380 / 465 / 320 |
| **Proved (of 18)** | | 14 / 15 / 14 | 16 / 16 / 16 | 16 / 16 / 16 | 18 / 16 / 18 |
| **Total time of the nine instructions (s)** | | 9,949 / 9,975 / 12,324 | 5,931 / 5,934 / 5,637 | 6,909 / 6,476 / 6,626 | 6,135 / 6,518 / 5,920 |

Notes.

- Source: `experiments/all8-rerun-2026-12-07/stage-2/checks/d22-table.md`, `d23-table.md`, `d24-table.md` (per-draw tables, merged here without change except by the conditional-final rule below; their per-cell end reasons are listed there).
- "—" = not proved by second 1,800. Total time of the nine instructions: per instruction the later of RD and PC, 1,800 s when either is open (recomputed from the cells and checked).
- BH-S at T = 450 and T = 600: shared pool, no LLM. BH-S+: schedule C, T = 600.
- Conditional finals: a property credited in a conditional final (stage `cfinal-bh` or `cfinal-m2`) is credited at its verdict stamp on the case clock, as the stage-2 protocol does for every other final: the final's `branches.<bh|m2>.cfinal.dispatch_t` in the unit's cell.json + (t of the last verdict line of the property − t of the `wrapper_start` line) in `experiments/all8-rerun-2026-12-07/stage-1/global/<unit>/stamps/a8-g-<unit>-cfinal-<bh|m2>.jsonl`. The stage tools stored the call end for these calls; the generator applies the stamp and changes no record. Calls: BH slt-23 PC (`cfinal-bh`): stamp 464.6 s, stored call end 1,783.0 s.
- Cells changed from the stage-2 draw tables by that rule (BH-S and BH-S+ use the corrected own BH time when it is <= T, else their stored session or learning time; the summary rows move with the cells): d23 SLT PC BH alone: 1,783 -> 465; d23 SLT PC BH-S T = 600: 682 -> 465; d23 SLT PC BH-S+ (C, T = 600): 705 -> 465.
