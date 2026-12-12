**M3 against BH per property and draw** (draws 22 / 23 / 24; seconds on the case clock; "—" = not proved in 1,800 s; class: F = M3 earlier by more than 300 s, = = within 300 s, S = M3 later by more than 300 s, BH / M3 = only that method proves)

| Case | Prop. | BH | M3, clock time | Contract session | M3, work time | Class, clock | Class, work |
|---|---|---|---|---|---|---|---|
| ADD | RD | 466 / 447 / 453 | 465 / 448 / 457 | 203 / 192 / 200 | 668 / 640 / 657 | = / = / = | = / = / = |
| ADD | PC | 1,258 / 1,238 / 1,553 | 718 / 1,553 / 699 | 203 / 192 / 200 | 922 / 1,745 / 900 | F / S / F | F / S / F |
| XORI | RD | 318 / 508 / 475 | 318 / 519 / 477 | 205 / 198 / 190 | 523 / 717 / 667 | = / = / = | = / = / = |
| XORI | PC | — / 1,556 / 1,493 | — / 1,166 / 1,454 | 205 / 198 / 190 | — / 1,364 / 1,644 | — / F / = | — / = / = |
| SRAI | RD | 656 / 594 / 668 | 196 / 251 / 208 | 193 / 245 / 202 | 389 / 497 / 410 | F / F / F | = / = / = |
| SRAI | PC | 885 / 1,776 / 1,729 | — / — / 1,723 | 193 / 245 / 202 | — / — / 1,925 | BH / BH / = | BH / BH / = |
| JALR | RD | — / — / — | — / — / — | 147 / 146 / 149 | — / — / — | — / — / — | — / — / — |
| JALR | PC | 500 / 284 / 293 | 493 / 284 / 293 | 147 / 146 / 149 | 640 / 429 / 442 | = / = / = | = / = / = |
| SW | RD | 69 / 69 / 68 | 69 / 69 / 68 | 150 / 167 / 148 | 219 / 236 / 216 | = / = / = | = / = / = |
| SW | PC | 867 / 484 / — | 770 / 484 / — | 150 / 167 / 148 | 921 / 651 / — | = / = / — | = / = / — |
| BGE | RD | — / — / — | — / — / — | 147 / 152 / 157 | — / — / — | — / — / — | — / — / — |
| BGE | PC | — / — / — | — / — / — | 147 / 152 / 157 | — / — / — | — / — / — | — / — / — |
| ANDI | RD | 464 / 296 / 536 | 466 / 296 / 537 | 194 / 193 / 203 | 660 / 488 / 740 | = / = / = | = / = / = |
| ANDI | PC | 707 / 605 / 1,445 | 1,427 / 437 / 779 | 194 / 193 / 203 | 1,621 / 630 / 981 | S / = / F | S / = / F |
| SB | RD | 69 / 69 / 69 | 69 / 69 / 69 | 70 / 70 / 70 | 139 / 139 / 139 | = / = / = | = / = / = |
| SB | PC | 452 / 252 / 385 | 457 / 252 / 385 | 70 / 70 / 70 | 527 / 321 / 455 | = / = / = | = / = / = |
| SLT | RD | 67 / 67 / 67 | 67 / 67 / 67 | 201 / 199 / 192 | 268 / 265 / 259 | = / = / = | = / = / = |
| SLT | PC | 380 / 465 / 320 | 380 / 1,269 / 320 | 201 / 199 / 192 | 581 / 1,467 / 512 | = / S / = | = / S / = |

**Counts over the three draws (27 per property)**

| Prop. | Both prove | Clock: F / = / S | Work: F / = / S | BH only | M3 only | Neither |
|---|---|---|---|---|---|---|
| RD | 21 | 3 / 18 / 0 | 0 / 21 / 0 | 0 | 0 | 6 |
| PC | 20 | 4 / 13 / 3 | 3 / 14 / 3 | 2 | 0 | 5 |

Notes.

- BH: `experiments/all8-rerun-2026-12-07/stage-2/pools/d<d>-p2list.json` (`bh_alone`), M3: `experiments/all8-rerun-2026-12-07/stage-1/m2c/cells/a8-m2c-<case>-<d>/audit.json` (`recomputed.credit`), the same values as Table 1. Contract session: `experiments/all8-rerun-2026-12-07/stage-1/con/runs/a8-c-<case>-<d>/result.json`, `timing.elapsed_seconds` (start of the contract learner's first step to the end of its last step; 69.9–245.2 s here).
- Work time added = M3 clock time + the length of the contract session, the definition of the December 3 report (`report/REPORT.md`), section 1: M3 runs two tool sessions at once while the contract is learned, so the sum estimates a resource-equal sequential version. It is an estimate and is not limited to 1,800 s; only clock time is credited.
- Classes compare M3 with BH where both prove (difference = M3 minus BH, margin 300 s, strict). BH only: SRAI PC draw 22, SRAI PC draw 23. M3 only: none.
- Conditional finals: a property credited in a conditional final (stage `cfinal-bh` or `cfinal-m2`) is credited at its verdict stamp on the case clock, as the stage-2 protocol does for every other final: the final's `branches.<bh|m2>.cfinal.dispatch_t` in the unit's cell.json + (t of the last verdict line of the property − t of the `wrapper_start` line) in `experiments/all8-rerun-2026-12-07/stage-1/global/<unit>/stamps/a8-g-<unit>-cfinal-<bh|m2>.jsonl`. The stage tools stored the call end for these calls; the generator applies the stamp and changes no record. Calls: BH slt-23 PC (`cfinal-bh`): stamp 464.6 s, stored call end 1,783.0 s.
- M3's own credit is unchanged by that rule: `recomputed.credit` takes the earliest of the prefix, learner and cut-final `on_determined` stamps, none of them a conditional final.
