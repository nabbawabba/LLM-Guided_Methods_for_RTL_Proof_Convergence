# The two cuts: Cut 1 (`rf_ram`) and Cut 2 (`rf_ram_if`), BC and M1

Seconds on the 1,800 s case clock. Cut 1: the RD / PC values are the BC and M1 columns of `main-comparison.md` (record draws 41 / 42 / 43, ‡ = registered technical repeat, draw 53); only the time at which the contract was complete is added here. Cut 2: one draw per cell. From scratch: six instructions (ANDI, SB, SLT not run: `n.r.`). Contract given: nine instructions. `false cex` = the property ended with a false counterexample (`abstract_cex_unresolved`); `—` = not proved inside 1,800 s; `not complete (false cex)` = the contract was not complete because a property ended with a false counterexample. Contract rounds are shown for the from-scratch cells only.

| Case | Row | BC Cut 1 (41 / 42 / 43) | BC Cut 2 from scratch | BC Cut 2 contract given | M1 Cut 1 (41 / 42 / 43) | M1 Cut 2 from scratch | M1 Cut 2 contract given |
|---|---|---|---|---|---|---|---|
| ADD | RD | see main-comparison.md | false cex | — | see main-comparison.md | false cex | 554 |
|  | PC | see main-comparison.md | 1,517 | — | see main-comparison.md | 1,718 | — |
|  | Contract complete at (s) | 195 / 206 / 206‡ | not complete (false cex) | 134 | 207 / 200 / 203 | not complete (false cex) | 140 |
|  | Contract rounds |  | 4 |  |  | 4 |  |
|  | Final proof starts (s) |  | 764 | 145 |  | 887 | 577 |
| XORI | RD | see main-comparison.md | false cex | — | see main-comparison.md | false cex | 516 |
|  | PC | see main-comparison.md | false cex | — | see main-comparison.md | 1,518 | 1,266 |
|  | Contract complete at (s) | 211 / 202 / 191‡ | not complete (false cex) | 135 | 203 / 201 / 204 | not complete (false cex) | 140 |
|  | Contract rounds |  | 4 |  |  | 4 |  |
|  | Final proof starts (s) |  | 697 | 146 |  | 853 | 538 |
| SRAI | RD | see main-comparison.md | false cex | 242 | see main-comparison.md | false cex | 1,115 |
|  | PC | see main-comparison.md | 1,611 | 1,401 | see main-comparison.md | 1,609 | — |
|  | Contract complete at (s) | 203 / 202 / 197‡ | not complete (false cex) | 132 | 196 / 209 / 212 | not complete (false cex) | 139 |
|  | Contract rounds |  | 4 |  |  | 4 |  |
|  | Final proof starts (s) |  | 907 | 143 |  | 887 | 540 |
| JALR | RD | see main-comparison.md | false cex | — | see main-comparison.md | false cex | — |
|  | PC | see main-comparison.md | false cex | 593 | see main-comparison.md | false cex | 329 |
|  | Contract complete at (s) | 140 / 140 / 157‡ | not complete (false cex) | 133 | 157 / 162 / 149 | not complete (false cex) | 140 |
|  | Contract rounds |  | 4 |  |  | 4 |  |
|  | Final proof starts (s) |  | 759 | 143 |  | 735 | 344 |
| SW | RD | see main-comparison.md | false cex | 134 | see main-comparison.md | false cex | 140 |
|  | PC | see main-comparison.md | false cex | — | see main-comparison.md | false cex | — |
|  | Contract complete at (s) | 141 / 153 / 140 | not complete (false cex) | 134 | 154 / 150 / 156 | not complete (false cex) | 140 |
|  | Contract rounds |  | 4 |  |  | 4 |  |
|  | Final proof starts (s) |  | 748 | 146 |  | 722 | 495 |
| BGE | RD | see main-comparison.md | false cex | — | see main-comparison.md | false cex | — |
|  | PC | see main-comparison.md | false cex | — | see main-comparison.md | false cex | — |
|  | Contract complete at (s) | 146 / 152 / 156 | not complete (false cex) | 152 | 155 / 159 / 163 | not complete (false cex) | 156 |
|  | Contract rounds |  | 4 |  |  | 4 |  |
|  | Final proof starts (s) |  | 825 | 163 |  | 718 | 527 |
| ANDI | RD | see main-comparison.md | n.r. | — | see main-comparison.md | n.r. | 539 |
|  | PC | see main-comparison.md | n.r. | — | see main-comparison.md | n.r. | 1,196 |
|  | Contract complete at (s) | 201 / 194 / 192 | n.r. | 142 | 215 / 209 / 214 | n.r. | 143 |
|  | Contract rounds |  | n.r. |  |  | n.r. |  |
|  | Final proof starts (s) |  | n.r. | 156 |  | n.r. | 563 |
| SB | RD | see main-comparison.md | n.r. | 136 | see main-comparison.md | n.r. | 140 |
|  | PC | see main-comparison.md | n.r. | 1,036 | see main-comparison.md | n.r. | — |
|  | Contract complete at (s) | 71 / 71 / 70 | n.r. | 136 | 80 / 80 / 78 | n.r. | 140 |
|  | Contract rounds |  | n.r. |  |  | n.r. |  |
|  | Final proof starts (s) |  | n.r. | 146 |  | n.r. | 535 |
| SLT | RD | see main-comparison.md | n.r. | 134 | see main-comparison.md | n.r. | 135 |
|  | PC | see main-comparison.md | n.r. | 1,224 | see main-comparison.md | n.r. | 1,222 |
|  | Contract complete at (s) | 201 / 201 / 198 | n.r. | 134 | 195 / 202 / 210 | n.r. | 135 |
|  | Contract rounds |  | n.r. |  |  | n.r. |  |
|  | Final proof starts (s) |  | n.r. | 144 |  | n.r. | 146 |

Cut 2 cells: from scratch `rx-<bc|m1r>-<case>-rcasf-1` (ADD: `rcasf-2`; `rcasf-1` of ADD ended in an infrastructure failure of its final and is not used); contract given `rx-<bc|m1r>-<case>-rcasfs-bge-1` (BGE: `rcasfs-add-1`).

**Runs that learned the contract sets given at Cut 2** (separate runs, BC only, at most ten contract rounds, 3,600 s clock; seconds on the run's own clock). The BGE set is given to every `rcasfs-bge-1` cell; the ADD set is given to the two `rcasfs-add-1` cells (BGE).

| Run | Case | Contract rounds | Contract complete at (s) |
|---|---|---|---|
| `rx-bc-add-rcasf-n10-1` | ADD | 5 | 1,305 |
| `rx-bc-bge-rcasf-n10-1` | BGE | 8 | 1,539 |

## How the values are read

`E` = `experiments/all8-rerun-2026-12-07`, `X` = `experiments/boundary-rfram-2026-12-01/stage-x`.

- **Cut 2 RD / PC**: `X/cells/<cell>/fresh.json`, field `/credit/<rd|pc>`: `credited` true -> `offset_seconds` (whole seconds, half up); `label` = `abstract_cex_unresolved` -> `false cex`; else `—`. The cell is used only if `/outcome` is `completed` and `/final/label` is `final_completed`.
- **Final proof starts**: same file, `/final/dispatch_offset` when `/final/launched` is true.
- **Contract complete at** (Cut 1: `E/stage-4/runs/<cell>/guard.jsonl`; Cut 2: `X/runs/<cell>/guard.jsonl`): the first `step_end` event not followed, before the next `step_start`, by a `turn_start` of `kind` `contract` is the completion step; value = that line's `monotonic` minus its `t0` (`paper-index.csv` gives the line number), whole seconds half up. It is an upper bound: the step also contains the run after the consumer check. For "contract given" the step contains the re-proof of the given laws; the time to learn the set (table of the learning runs) is not included.
- **Contract rounds**: `X/runs/<cell>/guard.jsonl`, the number of lines whose `event` is `turn_start` and whose `kind` is `contract`.
- **Given set**: each contract-given cell names the run that learned its set in `X/cells/<cell>/fresh.json`, `/final/report/mapping/contracts/<k>/seed_source_cell`.

## Records

| Column | Case | Draw / cell | Record files |
|---|---|---|---|
| BC Cut 1 | ADD | 41 | [experiments/all8-rerun-2026-12-07/stage-4/runs/a8-bc-add-41/guard.jsonl](../../experiments/all8-rerun-2026-12-07/stage-4/runs/a8-bc-add-41/guard.jsonl) |
| BC Cut 1 | ADD | 42 | [experiments/all8-rerun-2026-12-07/stage-4/runs/a8-bc-add-42/guard.jsonl](../../experiments/all8-rerun-2026-12-07/stage-4/runs/a8-bc-add-42/guard.jsonl) |
| BC Cut 1 | ADD | 53 | [experiments/all8-rerun-2026-12-07/stage-4/runs/a8-bc-add-53/guard.jsonl](../../experiments/all8-rerun-2026-12-07/stage-4/runs/a8-bc-add-53/guard.jsonl) |
| BC Cut 2 from scratch | ADD | rx-bc-add-rcasf-2 | [experiments/boundary-rfram-2026-12-01/stage-x/cells/rx-bc-add-rcasf-2/fresh.json](../../experiments/boundary-rfram-2026-12-01/stage-x/cells/rx-bc-add-rcasf-2/fresh.json)<br>[experiments/boundary-rfram-2026-12-01/stage-x/runs/rx-bc-add-rcasf-2/guard.jsonl](../../experiments/boundary-rfram-2026-12-01/stage-x/runs/rx-bc-add-rcasf-2/guard.jsonl) |
| BC Cut 2 contract given | ADD | rx-bc-add-rcasfs-bge-1 | [experiments/boundary-rfram-2026-12-01/stage-x/cells/rx-bc-add-rcasfs-bge-1/fresh.json](../../experiments/boundary-rfram-2026-12-01/stage-x/cells/rx-bc-add-rcasfs-bge-1/fresh.json)<br>[experiments/boundary-rfram-2026-12-01/stage-x/runs/rx-bc-add-rcasfs-bge-1/guard.jsonl](../../experiments/boundary-rfram-2026-12-01/stage-x/runs/rx-bc-add-rcasfs-bge-1/guard.jsonl) |
| BC Cut 1 | XORI | 41 | [experiments/all8-rerun-2026-12-07/stage-4/runs/a8-bc-xori-41/guard.jsonl](../../experiments/all8-rerun-2026-12-07/stage-4/runs/a8-bc-xori-41/guard.jsonl) |
| BC Cut 1 | XORI | 42 | [experiments/all8-rerun-2026-12-07/stage-4/runs/a8-bc-xori-42/guard.jsonl](../../experiments/all8-rerun-2026-12-07/stage-4/runs/a8-bc-xori-42/guard.jsonl) |
| BC Cut 1 | XORI | 53 | [experiments/all8-rerun-2026-12-07/stage-4/runs/a8-bc-xori-53/guard.jsonl](../../experiments/all8-rerun-2026-12-07/stage-4/runs/a8-bc-xori-53/guard.jsonl) |
| BC Cut 2 from scratch | XORI | rx-bc-xori-rcasf-1 | [experiments/boundary-rfram-2026-12-01/stage-x/cells/rx-bc-xori-rcasf-1/fresh.json](../../experiments/boundary-rfram-2026-12-01/stage-x/cells/rx-bc-xori-rcasf-1/fresh.json)<br>[experiments/boundary-rfram-2026-12-01/stage-x/runs/rx-bc-xori-rcasf-1/guard.jsonl](../../experiments/boundary-rfram-2026-12-01/stage-x/runs/rx-bc-xori-rcasf-1/guard.jsonl) |
| BC Cut 2 contract given | XORI | rx-bc-xori-rcasfs-bge-1 | [experiments/boundary-rfram-2026-12-01/stage-x/cells/rx-bc-xori-rcasfs-bge-1/fresh.json](../../experiments/boundary-rfram-2026-12-01/stage-x/cells/rx-bc-xori-rcasfs-bge-1/fresh.json)<br>[experiments/boundary-rfram-2026-12-01/stage-x/runs/rx-bc-xori-rcasfs-bge-1/guard.jsonl](../../experiments/boundary-rfram-2026-12-01/stage-x/runs/rx-bc-xori-rcasfs-bge-1/guard.jsonl) |
| BC Cut 1 | SRAI | 41 | [experiments/all8-rerun-2026-12-07/stage-4/runs/a8-bc-srai-41/guard.jsonl](../../experiments/all8-rerun-2026-12-07/stage-4/runs/a8-bc-srai-41/guard.jsonl) |
| BC Cut 1 | SRAI | 42 | [experiments/all8-rerun-2026-12-07/stage-4/runs/a8-bc-srai-42/guard.jsonl](../../experiments/all8-rerun-2026-12-07/stage-4/runs/a8-bc-srai-42/guard.jsonl) |
| BC Cut 1 | SRAI | 53 | [experiments/all8-rerun-2026-12-07/stage-4/runs/a8-bc-srai-53/guard.jsonl](../../experiments/all8-rerun-2026-12-07/stage-4/runs/a8-bc-srai-53/guard.jsonl) |
| BC Cut 2 from scratch | SRAI | rx-bc-srai-rcasf-1 | [experiments/boundary-rfram-2026-12-01/stage-x/cells/rx-bc-srai-rcasf-1/fresh.json](../../experiments/boundary-rfram-2026-12-01/stage-x/cells/rx-bc-srai-rcasf-1/fresh.json)<br>[experiments/boundary-rfram-2026-12-01/stage-x/runs/rx-bc-srai-rcasf-1/guard.jsonl](../../experiments/boundary-rfram-2026-12-01/stage-x/runs/rx-bc-srai-rcasf-1/guard.jsonl) |
| BC Cut 2 contract given | SRAI | rx-bc-srai-rcasfs-bge-1 | [experiments/boundary-rfram-2026-12-01/stage-x/cells/rx-bc-srai-rcasfs-bge-1/fresh.json](../../experiments/boundary-rfram-2026-12-01/stage-x/cells/rx-bc-srai-rcasfs-bge-1/fresh.json)<br>[experiments/boundary-rfram-2026-12-01/stage-x/runs/rx-bc-srai-rcasfs-bge-1/guard.jsonl](../../experiments/boundary-rfram-2026-12-01/stage-x/runs/rx-bc-srai-rcasfs-bge-1/guard.jsonl) |
| BC Cut 1 | JALR | 41 | [experiments/all8-rerun-2026-12-07/stage-4/runs/a8-bc-jalr-41/guard.jsonl](../../experiments/all8-rerun-2026-12-07/stage-4/runs/a8-bc-jalr-41/guard.jsonl) |
| BC Cut 1 | JALR | 42 | [experiments/all8-rerun-2026-12-07/stage-4/runs/a8-bc-jalr-42/guard.jsonl](../../experiments/all8-rerun-2026-12-07/stage-4/runs/a8-bc-jalr-42/guard.jsonl) |
| BC Cut 1 | JALR | 53 | [experiments/all8-rerun-2026-12-07/stage-4/runs/a8-bc-jalr-53/guard.jsonl](../../experiments/all8-rerun-2026-12-07/stage-4/runs/a8-bc-jalr-53/guard.jsonl) |
| BC Cut 2 from scratch | JALR | rx-bc-jalr-rcasf-1 | [experiments/boundary-rfram-2026-12-01/stage-x/cells/rx-bc-jalr-rcasf-1/fresh.json](../../experiments/boundary-rfram-2026-12-01/stage-x/cells/rx-bc-jalr-rcasf-1/fresh.json)<br>[experiments/boundary-rfram-2026-12-01/stage-x/runs/rx-bc-jalr-rcasf-1/guard.jsonl](../../experiments/boundary-rfram-2026-12-01/stage-x/runs/rx-bc-jalr-rcasf-1/guard.jsonl) |
| BC Cut 2 contract given | JALR | rx-bc-jalr-rcasfs-bge-1 | [experiments/boundary-rfram-2026-12-01/stage-x/cells/rx-bc-jalr-rcasfs-bge-1/fresh.json](../../experiments/boundary-rfram-2026-12-01/stage-x/cells/rx-bc-jalr-rcasfs-bge-1/fresh.json)<br>[experiments/boundary-rfram-2026-12-01/stage-x/runs/rx-bc-jalr-rcasfs-bge-1/guard.jsonl](../../experiments/boundary-rfram-2026-12-01/stage-x/runs/rx-bc-jalr-rcasfs-bge-1/guard.jsonl) |
| BC Cut 1 | SW | 41 | [experiments/all8-rerun-2026-12-07/stage-4/runs/a8-bc-sw-41/guard.jsonl](../../experiments/all8-rerun-2026-12-07/stage-4/runs/a8-bc-sw-41/guard.jsonl) |
| BC Cut 1 | SW | 42 | [experiments/all8-rerun-2026-12-07/stage-4/runs/a8-bc-sw-42/guard.jsonl](../../experiments/all8-rerun-2026-12-07/stage-4/runs/a8-bc-sw-42/guard.jsonl) |
| BC Cut 1 | SW | 43 | [experiments/all8-rerun-2026-12-07/stage-4/runs/a8-bc-sw-43/guard.jsonl](../../experiments/all8-rerun-2026-12-07/stage-4/runs/a8-bc-sw-43/guard.jsonl) |
| BC Cut 2 from scratch | SW | rx-bc-sw-rcasf-1 | [experiments/boundary-rfram-2026-12-01/stage-x/cells/rx-bc-sw-rcasf-1/fresh.json](../../experiments/boundary-rfram-2026-12-01/stage-x/cells/rx-bc-sw-rcasf-1/fresh.json)<br>[experiments/boundary-rfram-2026-12-01/stage-x/runs/rx-bc-sw-rcasf-1/guard.jsonl](../../experiments/boundary-rfram-2026-12-01/stage-x/runs/rx-bc-sw-rcasf-1/guard.jsonl) |
| BC Cut 2 contract given | SW | rx-bc-sw-rcasfs-bge-1 | [experiments/boundary-rfram-2026-12-01/stage-x/cells/rx-bc-sw-rcasfs-bge-1/fresh.json](../../experiments/boundary-rfram-2026-12-01/stage-x/cells/rx-bc-sw-rcasfs-bge-1/fresh.json)<br>[experiments/boundary-rfram-2026-12-01/stage-x/runs/rx-bc-sw-rcasfs-bge-1/guard.jsonl](../../experiments/boundary-rfram-2026-12-01/stage-x/runs/rx-bc-sw-rcasfs-bge-1/guard.jsonl) |
| BC Cut 1 | BGE | 41 | [experiments/all8-rerun-2026-12-07/stage-4/runs/a8-bc-bge-41/guard.jsonl](../../experiments/all8-rerun-2026-12-07/stage-4/runs/a8-bc-bge-41/guard.jsonl) |
| BC Cut 1 | BGE | 42 | [experiments/all8-rerun-2026-12-07/stage-4/runs/a8-bc-bge-42/guard.jsonl](../../experiments/all8-rerun-2026-12-07/stage-4/runs/a8-bc-bge-42/guard.jsonl) |
| BC Cut 1 | BGE | 43 | [experiments/all8-rerun-2026-12-07/stage-4/runs/a8-bc-bge-43/guard.jsonl](../../experiments/all8-rerun-2026-12-07/stage-4/runs/a8-bc-bge-43/guard.jsonl) |
| BC Cut 2 from scratch | BGE | rx-bc-bge-rcasf-1 | [experiments/boundary-rfram-2026-12-01/stage-x/cells/rx-bc-bge-rcasf-1/fresh.json](../../experiments/boundary-rfram-2026-12-01/stage-x/cells/rx-bc-bge-rcasf-1/fresh.json)<br>[experiments/boundary-rfram-2026-12-01/stage-x/runs/rx-bc-bge-rcasf-1/guard.jsonl](../../experiments/boundary-rfram-2026-12-01/stage-x/runs/rx-bc-bge-rcasf-1/guard.jsonl) |
| BC Cut 2 contract given | BGE | rx-bc-bge-rcasfs-add-1 | [experiments/boundary-rfram-2026-12-01/stage-x/cells/rx-bc-bge-rcasfs-add-1/fresh.json](../../experiments/boundary-rfram-2026-12-01/stage-x/cells/rx-bc-bge-rcasfs-add-1/fresh.json)<br>[experiments/boundary-rfram-2026-12-01/stage-x/runs/rx-bc-bge-rcasfs-add-1/guard.jsonl](../../experiments/boundary-rfram-2026-12-01/stage-x/runs/rx-bc-bge-rcasfs-add-1/guard.jsonl) |
| BC Cut 1 | ANDI | 41 | [experiments/all8-rerun-2026-12-07/stage-4/runs/a8-bc-andi-41/guard.jsonl](../../experiments/all8-rerun-2026-12-07/stage-4/runs/a8-bc-andi-41/guard.jsonl) |
| BC Cut 1 | ANDI | 42 | [experiments/all8-rerun-2026-12-07/stage-4/runs/a8-bc-andi-42/guard.jsonl](../../experiments/all8-rerun-2026-12-07/stage-4/runs/a8-bc-andi-42/guard.jsonl) |
| BC Cut 1 | ANDI | 43 | [experiments/all8-rerun-2026-12-07/stage-4/runs/a8-bc-andi-43/guard.jsonl](../../experiments/all8-rerun-2026-12-07/stage-4/runs/a8-bc-andi-43/guard.jsonl) |
| BC Cut 2 contract given | ANDI | rx-bc-andi-rcasfs-bge-1 | [experiments/boundary-rfram-2026-12-01/stage-x/cells/rx-bc-andi-rcasfs-bge-1/fresh.json](../../experiments/boundary-rfram-2026-12-01/stage-x/cells/rx-bc-andi-rcasfs-bge-1/fresh.json)<br>[experiments/boundary-rfram-2026-12-01/stage-x/runs/rx-bc-andi-rcasfs-bge-1/guard.jsonl](../../experiments/boundary-rfram-2026-12-01/stage-x/runs/rx-bc-andi-rcasfs-bge-1/guard.jsonl) |
| BC Cut 1 | SB | 41 | [experiments/all8-rerun-2026-12-07/stage-4/runs/a8-bc-sb-41/guard.jsonl](../../experiments/all8-rerun-2026-12-07/stage-4/runs/a8-bc-sb-41/guard.jsonl) |
| BC Cut 1 | SB | 42 | [experiments/all8-rerun-2026-12-07/stage-4/runs/a8-bc-sb-42/guard.jsonl](../../experiments/all8-rerun-2026-12-07/stage-4/runs/a8-bc-sb-42/guard.jsonl) |
| BC Cut 1 | SB | 43 | [experiments/all8-rerun-2026-12-07/stage-4/runs/a8-bc-sb-43/guard.jsonl](../../experiments/all8-rerun-2026-12-07/stage-4/runs/a8-bc-sb-43/guard.jsonl) |
| BC Cut 2 contract given | SB | rx-bc-sb-rcasfs-bge-1 | [experiments/boundary-rfram-2026-12-01/stage-x/cells/rx-bc-sb-rcasfs-bge-1/fresh.json](../../experiments/boundary-rfram-2026-12-01/stage-x/cells/rx-bc-sb-rcasfs-bge-1/fresh.json)<br>[experiments/boundary-rfram-2026-12-01/stage-x/runs/rx-bc-sb-rcasfs-bge-1/guard.jsonl](../../experiments/boundary-rfram-2026-12-01/stage-x/runs/rx-bc-sb-rcasfs-bge-1/guard.jsonl) |
| BC Cut 1 | SLT | 41 | [experiments/all8-rerun-2026-12-07/stage-4/runs/a8-bc-slt-41/guard.jsonl](../../experiments/all8-rerun-2026-12-07/stage-4/runs/a8-bc-slt-41/guard.jsonl) |
| BC Cut 1 | SLT | 42 | [experiments/all8-rerun-2026-12-07/stage-4/runs/a8-bc-slt-42/guard.jsonl](../../experiments/all8-rerun-2026-12-07/stage-4/runs/a8-bc-slt-42/guard.jsonl) |
| BC Cut 1 | SLT | 43 | [experiments/all8-rerun-2026-12-07/stage-4/runs/a8-bc-slt-43/guard.jsonl](../../experiments/all8-rerun-2026-12-07/stage-4/runs/a8-bc-slt-43/guard.jsonl) |
| BC Cut 2 contract given | SLT | rx-bc-slt-rcasfs-bge-1 | [experiments/boundary-rfram-2026-12-01/stage-x/cells/rx-bc-slt-rcasfs-bge-1/fresh.json](../../experiments/boundary-rfram-2026-12-01/stage-x/cells/rx-bc-slt-rcasfs-bge-1/fresh.json)<br>[experiments/boundary-rfram-2026-12-01/stage-x/runs/rx-bc-slt-rcasfs-bge-1/guard.jsonl](../../experiments/boundary-rfram-2026-12-01/stage-x/runs/rx-bc-slt-rcasfs-bge-1/guard.jsonl) |
| M1 Cut 1 | ADD | 41 | [experiments/all8-rerun-2026-12-07/stage-4/runs/a8-m1r-add-41/guard.jsonl](../../experiments/all8-rerun-2026-12-07/stage-4/runs/a8-m1r-add-41/guard.jsonl) |
| M1 Cut 1 | ADD | 42 | [experiments/all8-rerun-2026-12-07/stage-4/runs/a8-m1r-add-42/guard.jsonl](../../experiments/all8-rerun-2026-12-07/stage-4/runs/a8-m1r-add-42/guard.jsonl) |
| M1 Cut 1 | ADD | 43 | [experiments/all8-rerun-2026-12-07/stage-4/runs/a8-m1r-add-43/guard.jsonl](../../experiments/all8-rerun-2026-12-07/stage-4/runs/a8-m1r-add-43/guard.jsonl) |
| M1 Cut 2 from scratch | ADD | rx-m1r-add-rcasf-2 | [experiments/boundary-rfram-2026-12-01/stage-x/cells/rx-m1r-add-rcasf-2/fresh.json](../../experiments/boundary-rfram-2026-12-01/stage-x/cells/rx-m1r-add-rcasf-2/fresh.json)<br>[experiments/boundary-rfram-2026-12-01/stage-x/runs/rx-m1r-add-rcasf-2/guard.jsonl](../../experiments/boundary-rfram-2026-12-01/stage-x/runs/rx-m1r-add-rcasf-2/guard.jsonl) |
| M1 Cut 2 contract given | ADD | rx-m1r-add-rcasfs-bge-1 | [experiments/boundary-rfram-2026-12-01/stage-x/cells/rx-m1r-add-rcasfs-bge-1/fresh.json](../../experiments/boundary-rfram-2026-12-01/stage-x/cells/rx-m1r-add-rcasfs-bge-1/fresh.json)<br>[experiments/boundary-rfram-2026-12-01/stage-x/runs/rx-m1r-add-rcasfs-bge-1/guard.jsonl](../../experiments/boundary-rfram-2026-12-01/stage-x/runs/rx-m1r-add-rcasfs-bge-1/guard.jsonl) |
| M1 Cut 1 | XORI | 41 | [experiments/all8-rerun-2026-12-07/stage-4/runs/a8-m1r-xori-41/guard.jsonl](../../experiments/all8-rerun-2026-12-07/stage-4/runs/a8-m1r-xori-41/guard.jsonl) |
| M1 Cut 1 | XORI | 42 | [experiments/all8-rerun-2026-12-07/stage-4/runs/a8-m1r-xori-42/guard.jsonl](../../experiments/all8-rerun-2026-12-07/stage-4/runs/a8-m1r-xori-42/guard.jsonl) |
| M1 Cut 1 | XORI | 43 | [experiments/all8-rerun-2026-12-07/stage-4/runs/a8-m1r-xori-43/guard.jsonl](../../experiments/all8-rerun-2026-12-07/stage-4/runs/a8-m1r-xori-43/guard.jsonl) |
| M1 Cut 2 from scratch | XORI | rx-m1r-xori-rcasf-1 | [experiments/boundary-rfram-2026-12-01/stage-x/cells/rx-m1r-xori-rcasf-1/fresh.json](../../experiments/boundary-rfram-2026-12-01/stage-x/cells/rx-m1r-xori-rcasf-1/fresh.json)<br>[experiments/boundary-rfram-2026-12-01/stage-x/runs/rx-m1r-xori-rcasf-1/guard.jsonl](../../experiments/boundary-rfram-2026-12-01/stage-x/runs/rx-m1r-xori-rcasf-1/guard.jsonl) |
| M1 Cut 2 contract given | XORI | rx-m1r-xori-rcasfs-bge-1 | [experiments/boundary-rfram-2026-12-01/stage-x/cells/rx-m1r-xori-rcasfs-bge-1/fresh.json](../../experiments/boundary-rfram-2026-12-01/stage-x/cells/rx-m1r-xori-rcasfs-bge-1/fresh.json)<br>[experiments/boundary-rfram-2026-12-01/stage-x/runs/rx-m1r-xori-rcasfs-bge-1/guard.jsonl](../../experiments/boundary-rfram-2026-12-01/stage-x/runs/rx-m1r-xori-rcasfs-bge-1/guard.jsonl) |
| M1 Cut 1 | SRAI | 41 | [experiments/all8-rerun-2026-12-07/stage-4/runs/a8-m1r-srai-41/guard.jsonl](../../experiments/all8-rerun-2026-12-07/stage-4/runs/a8-m1r-srai-41/guard.jsonl) |
| M1 Cut 1 | SRAI | 42 | [experiments/all8-rerun-2026-12-07/stage-4/runs/a8-m1r-srai-42/guard.jsonl](../../experiments/all8-rerun-2026-12-07/stage-4/runs/a8-m1r-srai-42/guard.jsonl) |
| M1 Cut 1 | SRAI | 43 | [experiments/all8-rerun-2026-12-07/stage-4/runs/a8-m1r-srai-43/guard.jsonl](../../experiments/all8-rerun-2026-12-07/stage-4/runs/a8-m1r-srai-43/guard.jsonl) |
| M1 Cut 2 from scratch | SRAI | rx-m1r-srai-rcasf-1 | [experiments/boundary-rfram-2026-12-01/stage-x/cells/rx-m1r-srai-rcasf-1/fresh.json](../../experiments/boundary-rfram-2026-12-01/stage-x/cells/rx-m1r-srai-rcasf-1/fresh.json)<br>[experiments/boundary-rfram-2026-12-01/stage-x/runs/rx-m1r-srai-rcasf-1/guard.jsonl](../../experiments/boundary-rfram-2026-12-01/stage-x/runs/rx-m1r-srai-rcasf-1/guard.jsonl) |
| M1 Cut 2 contract given | SRAI | rx-m1r-srai-rcasfs-bge-1 | [experiments/boundary-rfram-2026-12-01/stage-x/cells/rx-m1r-srai-rcasfs-bge-1/fresh.json](../../experiments/boundary-rfram-2026-12-01/stage-x/cells/rx-m1r-srai-rcasfs-bge-1/fresh.json)<br>[experiments/boundary-rfram-2026-12-01/stage-x/runs/rx-m1r-srai-rcasfs-bge-1/guard.jsonl](../../experiments/boundary-rfram-2026-12-01/stage-x/runs/rx-m1r-srai-rcasfs-bge-1/guard.jsonl) |
| M1 Cut 1 | JALR | 41 | [experiments/all8-rerun-2026-12-07/stage-4/runs/a8-m1r-jalr-41/guard.jsonl](../../experiments/all8-rerun-2026-12-07/stage-4/runs/a8-m1r-jalr-41/guard.jsonl) |
| M1 Cut 1 | JALR | 42 | [experiments/all8-rerun-2026-12-07/stage-4/runs/a8-m1r-jalr-42/guard.jsonl](../../experiments/all8-rerun-2026-12-07/stage-4/runs/a8-m1r-jalr-42/guard.jsonl) |
| M1 Cut 1 | JALR | 43 | [experiments/all8-rerun-2026-12-07/stage-4/runs/a8-m1r-jalr-43/guard.jsonl](../../experiments/all8-rerun-2026-12-07/stage-4/runs/a8-m1r-jalr-43/guard.jsonl) |
| M1 Cut 2 from scratch | JALR | rx-m1r-jalr-rcasf-1 | [experiments/boundary-rfram-2026-12-01/stage-x/cells/rx-m1r-jalr-rcasf-1/fresh.json](../../experiments/boundary-rfram-2026-12-01/stage-x/cells/rx-m1r-jalr-rcasf-1/fresh.json)<br>[experiments/boundary-rfram-2026-12-01/stage-x/runs/rx-m1r-jalr-rcasf-1/guard.jsonl](../../experiments/boundary-rfram-2026-12-01/stage-x/runs/rx-m1r-jalr-rcasf-1/guard.jsonl) |
| M1 Cut 2 contract given | JALR | rx-m1r-jalr-rcasfs-bge-1 | [experiments/boundary-rfram-2026-12-01/stage-x/cells/rx-m1r-jalr-rcasfs-bge-1/fresh.json](../../experiments/boundary-rfram-2026-12-01/stage-x/cells/rx-m1r-jalr-rcasfs-bge-1/fresh.json)<br>[experiments/boundary-rfram-2026-12-01/stage-x/runs/rx-m1r-jalr-rcasfs-bge-1/guard.jsonl](../../experiments/boundary-rfram-2026-12-01/stage-x/runs/rx-m1r-jalr-rcasfs-bge-1/guard.jsonl) |
| M1 Cut 1 | SW | 41 | [experiments/all8-rerun-2026-12-07/stage-4/runs/a8-m1r-sw-41/guard.jsonl](../../experiments/all8-rerun-2026-12-07/stage-4/runs/a8-m1r-sw-41/guard.jsonl) |
| M1 Cut 1 | SW | 42 | [experiments/all8-rerun-2026-12-07/stage-4/runs/a8-m1r-sw-42/guard.jsonl](../../experiments/all8-rerun-2026-12-07/stage-4/runs/a8-m1r-sw-42/guard.jsonl) |
| M1 Cut 1 | SW | 43 | [experiments/all8-rerun-2026-12-07/stage-4/runs/a8-m1r-sw-43/guard.jsonl](../../experiments/all8-rerun-2026-12-07/stage-4/runs/a8-m1r-sw-43/guard.jsonl) |
| M1 Cut 2 from scratch | SW | rx-m1r-sw-rcasf-1 | [experiments/boundary-rfram-2026-12-01/stage-x/cells/rx-m1r-sw-rcasf-1/fresh.json](../../experiments/boundary-rfram-2026-12-01/stage-x/cells/rx-m1r-sw-rcasf-1/fresh.json)<br>[experiments/boundary-rfram-2026-12-01/stage-x/runs/rx-m1r-sw-rcasf-1/guard.jsonl](../../experiments/boundary-rfram-2026-12-01/stage-x/runs/rx-m1r-sw-rcasf-1/guard.jsonl) |
| M1 Cut 2 contract given | SW | rx-m1r-sw-rcasfs-bge-1 | [experiments/boundary-rfram-2026-12-01/stage-x/cells/rx-m1r-sw-rcasfs-bge-1/fresh.json](../../experiments/boundary-rfram-2026-12-01/stage-x/cells/rx-m1r-sw-rcasfs-bge-1/fresh.json)<br>[experiments/boundary-rfram-2026-12-01/stage-x/runs/rx-m1r-sw-rcasfs-bge-1/guard.jsonl](../../experiments/boundary-rfram-2026-12-01/stage-x/runs/rx-m1r-sw-rcasfs-bge-1/guard.jsonl) |
| M1 Cut 1 | BGE | 41 | [experiments/all8-rerun-2026-12-07/stage-4/runs/a8-m1r-bge-41/guard.jsonl](../../experiments/all8-rerun-2026-12-07/stage-4/runs/a8-m1r-bge-41/guard.jsonl) |
| M1 Cut 1 | BGE | 42 | [experiments/all8-rerun-2026-12-07/stage-4/runs/a8-m1r-bge-42/guard.jsonl](../../experiments/all8-rerun-2026-12-07/stage-4/runs/a8-m1r-bge-42/guard.jsonl) |
| M1 Cut 1 | BGE | 43 | [experiments/all8-rerun-2026-12-07/stage-4/runs/a8-m1r-bge-43/guard.jsonl](../../experiments/all8-rerun-2026-12-07/stage-4/runs/a8-m1r-bge-43/guard.jsonl) |
| M1 Cut 2 from scratch | BGE | rx-m1r-bge-rcasf-1 | [experiments/boundary-rfram-2026-12-01/stage-x/cells/rx-m1r-bge-rcasf-1/fresh.json](../../experiments/boundary-rfram-2026-12-01/stage-x/cells/rx-m1r-bge-rcasf-1/fresh.json)<br>[experiments/boundary-rfram-2026-12-01/stage-x/runs/rx-m1r-bge-rcasf-1/guard.jsonl](../../experiments/boundary-rfram-2026-12-01/stage-x/runs/rx-m1r-bge-rcasf-1/guard.jsonl) |
| M1 Cut 2 contract given | BGE | rx-m1r-bge-rcasfs-add-1 | [experiments/boundary-rfram-2026-12-01/stage-x/cells/rx-m1r-bge-rcasfs-add-1/fresh.json](../../experiments/boundary-rfram-2026-12-01/stage-x/cells/rx-m1r-bge-rcasfs-add-1/fresh.json)<br>[experiments/boundary-rfram-2026-12-01/stage-x/runs/rx-m1r-bge-rcasfs-add-1/guard.jsonl](../../experiments/boundary-rfram-2026-12-01/stage-x/runs/rx-m1r-bge-rcasfs-add-1/guard.jsonl) |
| M1 Cut 1 | ANDI | 41 | [experiments/all8-rerun-2026-12-07/stage-4/runs/a8-m1r-andi-41/guard.jsonl](../../experiments/all8-rerun-2026-12-07/stage-4/runs/a8-m1r-andi-41/guard.jsonl) |
| M1 Cut 1 | ANDI | 42 | [experiments/all8-rerun-2026-12-07/stage-4/runs/a8-m1r-andi-42/guard.jsonl](../../experiments/all8-rerun-2026-12-07/stage-4/runs/a8-m1r-andi-42/guard.jsonl) |
| M1 Cut 1 | ANDI | 43 | [experiments/all8-rerun-2026-12-07/stage-4/runs/a8-m1r-andi-43/guard.jsonl](../../experiments/all8-rerun-2026-12-07/stage-4/runs/a8-m1r-andi-43/guard.jsonl) |
| M1 Cut 2 contract given | ANDI | rx-m1r-andi-rcasfs-bge-1 | [experiments/boundary-rfram-2026-12-01/stage-x/cells/rx-m1r-andi-rcasfs-bge-1/fresh.json](../../experiments/boundary-rfram-2026-12-01/stage-x/cells/rx-m1r-andi-rcasfs-bge-1/fresh.json)<br>[experiments/boundary-rfram-2026-12-01/stage-x/runs/rx-m1r-andi-rcasfs-bge-1/guard.jsonl](../../experiments/boundary-rfram-2026-12-01/stage-x/runs/rx-m1r-andi-rcasfs-bge-1/guard.jsonl) |
| M1 Cut 1 | SB | 41 | [experiments/all8-rerun-2026-12-07/stage-4/runs/a8-m1r-sb-41/guard.jsonl](../../experiments/all8-rerun-2026-12-07/stage-4/runs/a8-m1r-sb-41/guard.jsonl) |
| M1 Cut 1 | SB | 42 | [experiments/all8-rerun-2026-12-07/stage-4/runs/a8-m1r-sb-42/guard.jsonl](../../experiments/all8-rerun-2026-12-07/stage-4/runs/a8-m1r-sb-42/guard.jsonl) |
| M1 Cut 1 | SB | 43 | [experiments/all8-rerun-2026-12-07/stage-4/runs/a8-m1r-sb-43/guard.jsonl](../../experiments/all8-rerun-2026-12-07/stage-4/runs/a8-m1r-sb-43/guard.jsonl) |
| M1 Cut 2 contract given | SB | rx-m1r-sb-rcasfs-bge-1 | [experiments/boundary-rfram-2026-12-01/stage-x/cells/rx-m1r-sb-rcasfs-bge-1/fresh.json](../../experiments/boundary-rfram-2026-12-01/stage-x/cells/rx-m1r-sb-rcasfs-bge-1/fresh.json)<br>[experiments/boundary-rfram-2026-12-01/stage-x/runs/rx-m1r-sb-rcasfs-bge-1/guard.jsonl](../../experiments/boundary-rfram-2026-12-01/stage-x/runs/rx-m1r-sb-rcasfs-bge-1/guard.jsonl) |
| M1 Cut 1 | SLT | 41 | [experiments/all8-rerun-2026-12-07/stage-4/runs/a8-m1r-slt-41/guard.jsonl](../../experiments/all8-rerun-2026-12-07/stage-4/runs/a8-m1r-slt-41/guard.jsonl) |
| M1 Cut 1 | SLT | 42 | [experiments/all8-rerun-2026-12-07/stage-4/runs/a8-m1r-slt-42/guard.jsonl](../../experiments/all8-rerun-2026-12-07/stage-4/runs/a8-m1r-slt-42/guard.jsonl) |
| M1 Cut 1 | SLT | 43 | [experiments/all8-rerun-2026-12-07/stage-4/runs/a8-m1r-slt-43/guard.jsonl](../../experiments/all8-rerun-2026-12-07/stage-4/runs/a8-m1r-slt-43/guard.jsonl) |
| M1 Cut 2 contract given | SLT | rx-m1r-slt-rcasfs-bge-1 | [experiments/boundary-rfram-2026-12-01/stage-x/cells/rx-m1r-slt-rcasfs-bge-1/fresh.json](../../experiments/boundary-rfram-2026-12-01/stage-x/cells/rx-m1r-slt-rcasfs-bge-1/fresh.json)<br>[experiments/boundary-rfram-2026-12-01/stage-x/runs/rx-m1r-slt-rcasfs-bge-1/guard.jsonl](../../experiments/boundary-rfram-2026-12-01/stage-x/runs/rx-m1r-slt-rcasfs-bge-1/guard.jsonl) |
| Cut 2 contract learning run | ADD | rx-bc-add-rcasf-n10-1 | [experiments/boundary-rfram-2026-12-01/stage-x/runs/rx-bc-add-rcasf-n10-1/guard.jsonl](../../experiments/boundary-rfram-2026-12-01/stage-x/runs/rx-bc-add-rcasf-n10-1/guard.jsonl) |
| Cut 2 contract learning run | BGE | rx-bc-bge-rcasf-n10-1 | [experiments/boundary-rfram-2026-12-01/stage-x/runs/rx-bc-bge-rcasf-n10-1/guard.jsonl](../../experiments/boundary-rfram-2026-12-01/stage-x/runs/rx-bc-bge-rcasf-n10-1/guard.jsonl) |

Generated by `report/all8-rerun-2026-12-07/tools/paper_data.py` from `report/all8-rerun-2026-12-07/raw/raw-index.csv` at Fri Dec 11 20:54:51 PST 2026.
