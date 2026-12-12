**Table 1 (all-8 rerun). Main result** (seconds on the case clock; BH and M3: draws 22 / 23 / 24; B0, BC and M1: draws 41 / 42 / 43; "—" = not proved; M3 in clock time; M2 = BH column).

| Case | Prop. | B0 | BC | M1 | BH | M3 |
|---|---|---|---|---|---|---|
| ADD | RD | — / 594 / — | — / — / — ‡ | 614 / 603 / 604 | 466 / 447 / 453 | 465 / 448 / 457 |
| ADD | PC | — / 951 / — | — / — / — ‡ | 1,357 / 1,066 / 1,322 | 1,258 / 1,238 / 1,553 | 718 / 1,553 / 699 |
| XORI | RD | — / — / — | — / 1,038 / — ‡ | 562 / 599 / 599 | 318 / 508 / 475 | 318 / 519 / 477 |
| XORI | PC | — / — / — | — / 1,614 / — ‡ | 1,215 / 884 / 1,232 | — / 1,556 / 1,493 | — / 1,166 / 1,454 |
| SRAI | RD | 176 / 148 / 146 | 203 / 202 / 197 ‡ | 196 / 209 / 212 | 656 / 594 / 668 | 196 / 251 / 208 |
| SRAI | PC | 1,490 / 1,680 / 997 | 1,301 / 968 / 1,077 ‡ | 1,163 / 1,021 / 1,145 | 885 / 1,776 / 1,729 | — / — / 1,723 |
| JALR | RD | — / — / — | — / — / — ‡ | — / — / — | — / — / — | — / — / — |
| JALR | PC | 461 / 445 / 451 | 589 / 589 / 605 ‡ | 337 / 339 / 332 | 500 / 284 / 293 | 493 / 284 / 293 |
| SW | RD | 33 / 35 / 36 | 141 / 153 / 140 | 154 / 150 / 156 | 69 / 69 / 68 | 69 / 69 / 68 |
| SW | PC | — / — / — | — / — / — | — / — / — | 867 / 484 / — | 770 / 484 / — |
| BGE | RD | — / — / — | — / — / — | — / — / — | — / — / — | — / — / — |
| BGE | PC | — / — / — | — / — / — | — / — / — | — / — / — | — / — / — |
| ANDI | RD | 786 / 780 / 780 | 917 / 910 / 639 | 626 / 617 / 610 | 464 / 296 / 536 | 466 / 296 / 537 |
| ANDI | PC | — / — / — | 1,516 / 1,639 / 1,116 | 1,094 / 1,101 / 887 | 707 / 605 / 1,445 | 1,427 / 437 / 779 |
| SB | RD | 8 / 7 / 7 | 71 / 71 / 70 | 80 / 80 / 78 | 69 / 69 / 69 | 69 / 69 / 69 |
| SB | PC | 928 / 942 / 931 | 449 / 230 / 498 | 855 / 285 / 665 | 452 / 252 / 385 | 457 / 252 / 385 |
| SLT | RD | 55 / 56 / 18 | 201 / 201 / 198 | 195 / 202 / 210 | 67 / 67 / 67 | 67 / 67 / 67 |
| SLT | PC | 998 / 990 / 1,011 | 731 / 693 / 963 | 1,032 / 776 / 751 | 380 / 465 / 320 | 380 / 1,269 / 320 |
| **Proved (of 18)** | | 9 / 11 / 9 | 10 / 12 / 10 | 14 / 14 / 14 | 14 / 15 / 14 | 13 / 14 / 14 |
| **Both props (of 9)** | | 3 / 4 / 3 | 4 / 5 / 4 | 6 / 6 / 6 | 6 / 7 / 6 | 5 / 6 / 6 |

Notes.

- Sources (relative to `experiments/all8-rerun-2026-12-07/`): BH from `stage-2/pools/d<d>-p2list.json` (`bh_alone`); M3 from `stage-1/m2c/cells/a8-m2c-<ins>-<d>/audit.json` (`recomputed.credit.<prop>.offset_seconds`); fork route from `pair.classification` in `stage-1/tools-global/roots/<ins>-<d>/client/cells/a8-g-<ins>-<d>/cell.json`; B0, BC and M1 from `stage-4/checks/a8-<b0|bc|m1r>-<ins>-<d>.json` (`credit_seconds`, `valid`); the seconds shown for BC and M1 are the cell's own record `stage-4/cells/a8-<bc|m1r>-<ins>-<d>/fresh.json` (`credit.<prop>.offset_seconds`), and for B0 the run's own record `stage-4/b0-1800-d<d>/serv_insn_<ins>/b0.json` (`classification.targets.<target>.determined_seconds_from_anchor`), each rounded once to a whole second (the check record stores them already rounded to 0.1 s).
- B0, BC and M1 are draws 41–43; BH and M3 are draws 22–24. The draw ids differ: the methods are independent runs, and draw 41 of B0 has nothing in common with draw 22 of BH.
- "—" = not proved: an explicit null / uncredited value in the record, or a stamp above 1,800 s. Draw 21 is void and not shown.
- `pending` = the cell has no check record yet (81 of 81 stage-4 cells have one); a count is given only when all nine cells of that method and draw have a valid record.
- Conditional finals: a property credited in a conditional final (stage `cfinal-bh` or `cfinal-m2`) is credited at its verdict stamp on the case clock, as the stage-2 protocol does for every other final: the final's `branches.<bh|m2>.cfinal.dispatch_t` in the unit's cell.json + (t of the last verdict line of the property − t of the `wrapper_start` line) in `experiments/all8-rerun-2026-12-07/stage-1/global/<unit>/stamps/a8-g-<unit>-cfinal-<bh|m2>.jsonl`. The stage tools stored the call end for these calls; the generator applies the stamp and changes no record. Calls: BH slt-23 PC (`cfinal-bh`): stamp 464.6 s, stored call end 1,783.0 s.
- ‡ BC ADD, draw 43: technical repeat (draw 53, `a8-bc-add-53`) of a8-bc-add-43, which was invalid: source_end: None porcelain_lines=None.
- ‡ BC XORI, draw 43: technical repeat (draw 53, `a8-bc-xori-53`) of a8-bc-xori-43, which was invalid: source_end: None porcelain_lines=None.
- ‡ BC SRAI, draw 43: technical repeat (draw 53, `a8-bc-srai-53`) of a8-bc-srai-43, which was invalid: source_end: None porcelain_lines=None.
- ‡ BC JALR, draw 43: technical repeat (draw 53, `a8-bc-jalr-53`) of a8-bc-jalr-43, which was invalid: source_end: None porcelain_lines=None.
- Check records whose `valid_reading` is a text, not a boolean: a8-m1r-sb-42: "valid (no final needed)".
- Native calls that waited more than 30 s in the shared queue: xori-23: serv_hierarchy-serv_insn_xori-global_fresh_final waited 70 s in the queue (`experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/xori-23/client/cells/a8-g-xori-23/cell.json`); xori-23: serv_hierarchy-serv_insn_xori-cut_final waited 78 s in the queue (`experiments/all8-rerun-2026-12-07/stage-1/m2c/cells/a8-m2c-xori-23/m2c.json`); srai-23: consumer waited 43 s in the queue (`experiments/all8-rerun-2026-12-07/stage-1/con/runs/a8-c-srai-23/result.json`).
- Fork route (`paired_conditional`; BH and M3 downstream differ): sw-22, bge-22, slt-23. All other units: `identical_downstream`.
