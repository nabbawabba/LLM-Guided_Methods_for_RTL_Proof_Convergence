**Properties proved inside 1,800 s, summed over three draws** (B0, BC, M1: draws 41–43; BH (= M2), M3, BH-S, BH-S+: draws 22–24)

| Properties | Max | B0 | BC | M1 | BH | M3 | BH-S (T = 600) | BH-S+ (C, T = 600) |
|---|---|---|---|---|---|---|---|---|
| ADD and XORI | 12 | 2 | 2 | 12 | 11 | 11 | 12 | 12 |
| JALR RD | 3 | 0 | 0 | 0 | 0 | 0 | 3 | 3 |
| BGE RD and PC | 6 | 0 | 0 | 0 | 0 | 0 | 0 | 4 |
| All other properties | 33 | 27 | 30 | 30 | 32 | 30 | 33 | 33 |
| **Total** | 54 | **29** | **32** | **42** | **43** | **41** | **48** | **52** |

Notes.

- B0, BC, M1: stage-4 check records (`experiments/all8-rerun-2026-12-07/stage-4/checks/a8-<b0|bc|m1r>-<case>-<41|42|43>.json`, `credit_seconds`), with the registered technical repeat (draw 53) in place of draw 43 where stage 4 registered one; BH: `experiments/all8-rerun-2026-12-07/stage-2/pools/d<d>-p2list.json` (`bh_alone`); M3: `experiments/all8-rerun-2026-12-07/stage-1/m2c/cells/a8-m2c-<case>-<d>/audit.json` — the same values as Table 1 (`rq1-table1.md`).
- BH-S (T = 600) and BH-S+ (schedule C, T = 600): the stage-2 draw tables `experiments/all8-rerun-2026-12-07/stage-2/checks/d<22|23|24>-table.md`, columns "BH-S T = 600" and "BH-S+ (C, T = 600)" (the tables `rq4-main.md` and `rq4-per-draw.md` are built from the same files).
- A property counts when the record gives a time of at most 1,800 s on the case clock. "All other properties" = the 11 properties not named above (ANDI, SB, SLT, SRAI, SW: RD and PC; JALR PC).
- Check against Table 1: the totals of the first five columns, recomputed here, equal the per-draw "Proved (of 18)" row of `rq1-table1.md` summed over the three draws (B0 29 vs 29; BC 32 vs 32; M1 42 vs 42; BH 43 vs 43; M3 41 vs 41).
- Conditional finals: a property credited in a conditional final (stage `cfinal-bh` or `cfinal-m2`) is credited at its verdict stamp on the case clock, as the stage-2 protocol does for every other final: the final's `branches.<bh|m2>.cfinal.dispatch_t` in the unit's cell.json + (t of the last verdict line of the property − t of the `wrapper_start` line) in `experiments/all8-rerun-2026-12-07/stage-1/global/<unit>/stamps/a8-g-<unit>-cfinal-<bh|m2>.jsonl`. The stage tools stored the call end for these calls; the generator applies the stamp and changes no record. Calls: BH slt-23 PC (`cfinal-bh`): stamp 464.6 s, stored call end 1,783.0 s.
