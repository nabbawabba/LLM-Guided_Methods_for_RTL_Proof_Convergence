**RQ6 on draws 22–24: BH alone against BH-S and BH-S+** (proved of 18 and total time per draw; change of total time against BH alone)

| Column | Draw 22 | Draw 23 | Draw 24 | Three draws |
|---|---|---|---|---|
| BH alone | 14 of 18 · 9,949 s | 15 of 18 · 9,975 s | 14 of 18 · 12,324 s | 43 of 54 · 32,248 s |
| BH-S T = 450 | 16 of 18 · 5,931 s (−40 %) | 16 of 18 · 5,934 s (−41 %) | 16 of 18 · 5,637 s (−54 %) | 48 of 54 · 17,502 s (−46 %) |
| BH-S T = 600 | 16 of 18 · 6,909 s (−31 %) | 16 of 18 · 6,476 s (−35 %) | 16 of 18 · 6,626 s (−46 %) | 48 of 54 · 20,011 s (−38 %) |
| BH-S+ (C, T = 600) | 18 of 18 · 6,135 s (−38 %) | 16 of 18 · 6,518 s (−35 %) | 18 of 18 · 5,920 s (−52 %) | 52 of 54 · 18,573 s (−42 %) |

**The two gaps per draw** (BGE RD / PC; JALR RD; seconds on the case clock, "—" = not proved)

| Draw | Property | BH alone | BH-S T = 450 | BH-S T = 600 | BH-S+ (C, T = 600) |
|---|---|---|---|---|---|
| 22 | BGE RD | — | — | — | 1,030 |
| 22 | BGE PC | — | — | — | 1,030 |
| 22 | JALR RD | — | 539 | 689 | 692 |
| 23 | BGE RD | — | — | — | — |
| 23 | BGE PC | — | — | — | — |
| 23 | JALR RD | — | 555 | 712 | 710 |
| 24 | BGE RD | — | — | — | 1,035 |
| 24 | BGE PC | — | — | — | 1,035 |
| 24 | JALR RD | — | 514 | 678 | 680 |

**Pool per draw**

| Draw | T | Pool size | Re-proof seconds, median (range) |
|---|---|---|---|
| 22 | 450 | 24 | 66.4 (60.6–74.6) |
| 22 | 600 | 26 | 73.8 (63.5–79.7) |
| 23 | 450 | 23 | 86.6 (78.6–93.6) |
| 23 | 600 | 25 | 94.7 (79.8–96.7) |
| 24 | 450 | 20 | 44.6 (43.8–45.0) |
| 24 | 600 | 26 | 56.9 (56.5–57.2) |

**Properties where BH-S (T = 600) or BH-S+ ends later than BH alone on the same draw**

| Draw | Column | Property | BH alone | Column | Later by |
|---|---|---|---|---|---|
| 22 | BH-S T = 600 | SRAI RD | 656 | 835 | 179 s |
| 22 | BH-S+ (C, T = 600) | SRAI RD | 656 | 813 | 157 s |
| 23 | BH-S T = 600 | ANDI PC | 605 | 696 | 91 s |
| 23 | BH-S+ (C, T = 600) | ANDI PC | 605 | 702 | 97 s |
| 24 | BH-S T = 600 | SRAI RD | 668 | 754 | 86 s |
| 24 | BH-S+ (C, T = 600) | SRAI RD | 668 | 794 | 126 s |

Notes.

- Source: the stage-2 draw tables `experiments/all8-rerun-2026-12-07/stage-2/checks/d<22|23|24>-table.md` (whole seconds on the case clock, as stored), the same files behind `rq4-main.md`. Totals are the tables' bottom rows (computed by stage 2 from unrounded times); proved counts and totals are recomputed here from the rounded rows and checked against them (the script refuses if a count differs or a total differs by more than 9 s of rounding).
- Total time, as stage 2 registered it (`experiments/all8-rerun-2026-12-07/stage-2/PROTOCOL.md`, Credit): "total time of the nine instructions = sum over instructions of max(RD, PC) when both have a time, else 1,800". Change = (column − BH alone) / BH alone, whole percent; for three draws, of the summed totals.
- Pool: `experiments/all8-rerun-2026-12-07/stage-2/bhs/collect.json` (`pool` and `pool_phase_s` of each BH-S session; median and range over the instructions run at that T).
- "Ends later": every property that BH alone proves and the column proves later (any positive difference of the stored whole seconds; no threshold) or does not prove. 6 such cases.
- Conditional finals: a property credited in a conditional final (stage `cfinal-bh` or `cfinal-m2`) is credited at its verdict stamp on the case clock, as the stage-2 protocol does for every other final: the final's `branches.<bh|m2>.cfinal.dispatch_t` in the unit's cell.json + (t of the last verdict line of the property − t of the `wrapper_start` line) in `experiments/all8-rerun-2026-12-07/stage-1/global/<unit>/stamps/a8-g-<unit>-cfinal-<bh|m2>.jsonl`. The stage tools stored the call end for these calls; the generator applies the stamp and changes no record. Calls: BH slt-23 PC (`cfinal-bh`): stamp 464.6 s, stored call end 1,783.0 s.
- The draw tables are read after that rule is applied (BH alone, and BH-S / BH-S+ where the corrected own BH time is <= T); the cells it changes are listed in `rq4-draws-22-24.md`.
