**The two cuts on the same six instructions** (ADD, XORI, SRAI, JALR, SW, BGE; properties proved inside 1,800 s)

| Method | Cut 1, draws 41 / 42 / 43 (of 12 each) | Cut 1, three draws (of 36) | Cut 2 from scratch (of 12, one draw) | Reference: Cut 1, all nine (of 18 per draw) | Reference: Cut 2 contract given, all nine (of 18, one draw) |
|---|---|---|---|---|---|
| BC | 4 / 6 / 4 | 14 | 2 | 10 / 12 / 10 | 8 |
| M1 | 8 / 8 / 8 | 24 | 3 | 14 / 14 / 14 | 11 |

**Per instruction** (properties proved of 2)

| Instruction | BC, Cut 1 | BC, Cut 2 from scratch | M1, Cut 1 | M1, Cut 2 from scratch |
|---|---|---|---|---|
| ADD | 0 / 0 / 0 | 1 | 2 / 2 / 2 | 1 |
| XORI | 0 / 2 / 0 | 0 | 2 / 2 / 2 | 1 |
| SRAI | 2 / 2 / 2 | 1 | 2 / 2 / 2 | 1 |
| JALR | 1 / 1 / 1 | 0 | 1 / 1 / 1 | 0 |
| SW | 1 / 1 / 1 | 0 | 1 / 1 / 1 | 0 |
| BGE | 0 / 0 / 0 | 0 | 0 / 0 / 0 | 0 |

Notes.

- Cut 1: stage-4 records as in `rq4-cut.md` (draws 41–43, registered repeat in place of draw 43 where stage 4 registered one). Cut 2: the December 2 cells under `experiments/boundary-rfram-2026-12-01/stage-x/cells/` used in `rq4-cut.md` (from scratch: `rcasf`, ADD draw 2; contract given: `rcasfs-bge`, BGE `rcasfs-add`).
- Cut 2 cells on record with these two variants: contract given, BC: 9 (rx-bc-add-rcasfs-bge-1, rx-bc-andi-rcasfs-bge-1, rx-bc-bge-rcasfs-add-1, rx-bc-jalr-rcasfs-bge-1, rx-bc-sb-rcasfs-bge-1, rx-bc-slt-rcasfs-bge-1, rx-bc-srai-rcasfs-bge-1, rx-bc-sw-rcasfs-bge-1, rx-bc-xori-rcasfs-bge-1); contract given, M1: 9 (rx-m1r-add-rcasfs-bge-1, rx-m1r-andi-rcasfs-bge-1, rx-m1r-bge-rcasfs-add-1, rx-m1r-jalr-rcasfs-bge-1, rx-m1r-sb-rcasfs-bge-1, rx-m1r-slt-rcasfs-bge-1, rx-m1r-srai-rcasfs-bge-1, rx-m1r-sw-rcasfs-bge-1, rx-m1r-xori-rcasfs-bge-1); from scratch, BC: 7 (rx-bc-add-rcasf-1, rx-bc-add-rcasf-2, rx-bc-bge-rcasf-1, rx-bc-jalr-rcasf-1, rx-bc-srai-rcasf-1, rx-bc-sw-rcasf-1, rx-bc-xori-rcasf-1); from scratch, M1: 7 (rx-m1r-add-rcasf-1, rx-m1r-add-rcasf-2, rx-m1r-bge-rcasf-1, rx-m1r-jalr-rcasf-1, rx-m1r-srai-rcasf-1, rx-m1r-sw-rcasf-1, rx-m1r-xori-rcasf-1). ADD from scratch has two draws; draw 1 ended in an infrastructure failure of its final and is not counted. Every other Cut 2 cell has one draw. Earlier development variants of the from-scratch loop (`r`, `rc`, `rca`, `rcas`) and the ten-round diagnostic (`-n10`) are not counted.
- Engine-setting audit of the 30 cells counted above (from scratch 12, contract given 18). Learning: `runs/<cell>/result.json`, `native_calls.calls[].engine_jobs` — 500 calls, 500 read 8. (The same block carries a field named `all_engine_jobs_2`, values True over all 32 cells on record; its name does not describe the per-call values and it is not used here.) Final: `cells/<cell>/fresh.json`, `final.report.parts.cut.width` (`problems` and the native read-back `readback.start / end[].max_jobs`) — 30 of 30 cells with no problem and read-back 8 at start and end. Model turns are not Jasper calls and carry no engine setting. The two uncounted ADD draw-1 cells (rx-bc-add-rcasf-1, rx-m1r-add-rcasf-1) have learning calls at 8 (52 calls) and no final width record (their final failed).
- Statement supported by these fields: every learning call of every counted cell reads engine_jobs 8 and no final reports a width problem.
