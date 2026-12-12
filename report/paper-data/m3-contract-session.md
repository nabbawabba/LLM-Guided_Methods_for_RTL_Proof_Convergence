# M3 contract learning time per unit, draws 22–24

One row per unit (instruction and record draw; 27 units). Route = the unit's `pair.classification`: `identical_downstream` = BH and M2 share one downstream final; `paired_conditional` = a helper was still unproved at 60 s and the unit took M2's inner decomposition at the fork second shown (case clock, one decimal). M3 contract session = seconds from the start of M3's contract learner's first step to the end of its last step, whole seconds half up.

| Unit | Route (`pair.classification`) | Fork at (s) | M3 contract session (s) |
|---|---|---|---|
| add-22 | identical_downstream |  | 203 |
| xori-22 | identical_downstream |  | 205 |
| srai-22 | identical_downstream |  | 193 |
| jalr-22 | identical_downstream |  | 147 |
| sw-22 | paired_conditional | 410.5 | 150 |
| bge-22 | paired_conditional | 350.8 | 147 |
| andi-22 | identical_downstream |  | 194 |
| sb-22 | identical_downstream |  | 70 |
| slt-22 | identical_downstream |  | 201 |
| add-23 | identical_downstream |  | 192 |
| xori-23 | identical_downstream |  | 198 |
| srai-23 | identical_downstream |  | 245 |
| jalr-23 | identical_downstream |  | 146 |
| sw-23 | identical_downstream |  | 167 |
| bge-23 | identical_downstream |  | 152 |
| andi-23 | identical_downstream |  | 193 |
| sb-23 | identical_downstream |  | 70 |
| slt-23 | paired_conditional | 374.1 | 199 |
| add-24 | identical_downstream |  | 200 |
| xori-24 | identical_downstream |  | 190 |
| srai-24 | identical_downstream |  | 202 |
| jalr-24 | identical_downstream |  | 149 |
| sw-24 | identical_downstream |  | 148 |
| bge-24 | identical_downstream |  | 157 |
| andi-24 | identical_downstream |  | 203 |
| sb-24 | identical_downstream |  | 70 |
| slt-24 | identical_downstream |  | 192 |

## How the values are read

`E` = `experiments/all8-rerun-2026-12-07`; unit cell = `E/stage-1/tools-global/roots/<case>-<d>/client/cells/a8-g-<case>-<d>/`.

- **Route**: unit cell `cell.json`, `/pair/classification`; fork second `/pair/fork_t`.
- **M3 contract session**: `E/stage-1/con/runs/a8-c-<case>-<d>/result.json`, `/timing/elapsed_seconds`.

## Records

| Unit | Record files |
|---|---|
| add-22 | [experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/add-22/client/cells/a8-g-add-22/cell.json](../../experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/add-22/client/cells/a8-g-add-22/cell.json)<br>[experiments/all8-rerun-2026-12-07/stage-1/con/runs/a8-c-add-22/result.json](../../experiments/all8-rerun-2026-12-07/stage-1/con/runs/a8-c-add-22/result.json) |
| xori-22 | [experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/xori-22/client/cells/a8-g-xori-22/cell.json](../../experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/xori-22/client/cells/a8-g-xori-22/cell.json)<br>[experiments/all8-rerun-2026-12-07/stage-1/con/runs/a8-c-xori-22/result.json](../../experiments/all8-rerun-2026-12-07/stage-1/con/runs/a8-c-xori-22/result.json) |
| srai-22 | [experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/srai-22/client/cells/a8-g-srai-22/cell.json](../../experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/srai-22/client/cells/a8-g-srai-22/cell.json)<br>[experiments/all8-rerun-2026-12-07/stage-1/con/runs/a8-c-srai-22/result.json](../../experiments/all8-rerun-2026-12-07/stage-1/con/runs/a8-c-srai-22/result.json) |
| jalr-22 | [experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/jalr-22/client/cells/a8-g-jalr-22/cell.json](../../experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/jalr-22/client/cells/a8-g-jalr-22/cell.json)<br>[experiments/all8-rerun-2026-12-07/stage-1/con/runs/a8-c-jalr-22/result.json](../../experiments/all8-rerun-2026-12-07/stage-1/con/runs/a8-c-jalr-22/result.json) |
| sw-22 | [experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/sw-22/client/cells/a8-g-sw-22/cell.json](../../experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/sw-22/client/cells/a8-g-sw-22/cell.json)<br>[experiments/all8-rerun-2026-12-07/stage-1/con/runs/a8-c-sw-22/result.json](../../experiments/all8-rerun-2026-12-07/stage-1/con/runs/a8-c-sw-22/result.json) |
| bge-22 | [experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/bge-22/client/cells/a8-g-bge-22/cell.json](../../experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/bge-22/client/cells/a8-g-bge-22/cell.json)<br>[experiments/all8-rerun-2026-12-07/stage-1/con/runs/a8-c-bge-22/result.json](../../experiments/all8-rerun-2026-12-07/stage-1/con/runs/a8-c-bge-22/result.json) |
| andi-22 | [experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/andi-22/client/cells/a8-g-andi-22/cell.json](../../experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/andi-22/client/cells/a8-g-andi-22/cell.json)<br>[experiments/all8-rerun-2026-12-07/stage-1/con/runs/a8-c-andi-22/result.json](../../experiments/all8-rerun-2026-12-07/stage-1/con/runs/a8-c-andi-22/result.json) |
| sb-22 | [experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/sb-22/client/cells/a8-g-sb-22/cell.json](../../experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/sb-22/client/cells/a8-g-sb-22/cell.json)<br>[experiments/all8-rerun-2026-12-07/stage-1/con/runs/a8-c-sb-22/result.json](../../experiments/all8-rerun-2026-12-07/stage-1/con/runs/a8-c-sb-22/result.json) |
| slt-22 | [experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/slt-22/client/cells/a8-g-slt-22/cell.json](../../experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/slt-22/client/cells/a8-g-slt-22/cell.json)<br>[experiments/all8-rerun-2026-12-07/stage-1/con/runs/a8-c-slt-22/result.json](../../experiments/all8-rerun-2026-12-07/stage-1/con/runs/a8-c-slt-22/result.json) |
| add-23 | [experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/add-23/client/cells/a8-g-add-23/cell.json](../../experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/add-23/client/cells/a8-g-add-23/cell.json)<br>[experiments/all8-rerun-2026-12-07/stage-1/con/runs/a8-c-add-23/result.json](../../experiments/all8-rerun-2026-12-07/stage-1/con/runs/a8-c-add-23/result.json) |
| xori-23 | [experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/xori-23/client/cells/a8-g-xori-23/cell.json](../../experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/xori-23/client/cells/a8-g-xori-23/cell.json)<br>[experiments/all8-rerun-2026-12-07/stage-1/con/runs/a8-c-xori-23/result.json](../../experiments/all8-rerun-2026-12-07/stage-1/con/runs/a8-c-xori-23/result.json) |
| srai-23 | [experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/srai-23/client/cells/a8-g-srai-23/cell.json](../../experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/srai-23/client/cells/a8-g-srai-23/cell.json)<br>[experiments/all8-rerun-2026-12-07/stage-1/con/runs/a8-c-srai-23/result.json](../../experiments/all8-rerun-2026-12-07/stage-1/con/runs/a8-c-srai-23/result.json) |
| jalr-23 | [experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/jalr-23/client/cells/a8-g-jalr-23/cell.json](../../experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/jalr-23/client/cells/a8-g-jalr-23/cell.json)<br>[experiments/all8-rerun-2026-12-07/stage-1/con/runs/a8-c-jalr-23/result.json](../../experiments/all8-rerun-2026-12-07/stage-1/con/runs/a8-c-jalr-23/result.json) |
| sw-23 | [experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/sw-23/client/cells/a8-g-sw-23/cell.json](../../experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/sw-23/client/cells/a8-g-sw-23/cell.json)<br>[experiments/all8-rerun-2026-12-07/stage-1/con/runs/a8-c-sw-23/result.json](../../experiments/all8-rerun-2026-12-07/stage-1/con/runs/a8-c-sw-23/result.json) |
| bge-23 | [experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/bge-23/client/cells/a8-g-bge-23/cell.json](../../experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/bge-23/client/cells/a8-g-bge-23/cell.json)<br>[experiments/all8-rerun-2026-12-07/stage-1/con/runs/a8-c-bge-23/result.json](../../experiments/all8-rerun-2026-12-07/stage-1/con/runs/a8-c-bge-23/result.json) |
| andi-23 | [experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/andi-23/client/cells/a8-g-andi-23/cell.json](../../experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/andi-23/client/cells/a8-g-andi-23/cell.json)<br>[experiments/all8-rerun-2026-12-07/stage-1/con/runs/a8-c-andi-23/result.json](../../experiments/all8-rerun-2026-12-07/stage-1/con/runs/a8-c-andi-23/result.json) |
| sb-23 | [experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/sb-23/client/cells/a8-g-sb-23/cell.json](../../experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/sb-23/client/cells/a8-g-sb-23/cell.json)<br>[experiments/all8-rerun-2026-12-07/stage-1/con/runs/a8-c-sb-23/result.json](../../experiments/all8-rerun-2026-12-07/stage-1/con/runs/a8-c-sb-23/result.json) |
| slt-23 | [experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/slt-23/client/cells/a8-g-slt-23/cell.json](../../experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/slt-23/client/cells/a8-g-slt-23/cell.json)<br>[experiments/all8-rerun-2026-12-07/stage-1/con/runs/a8-c-slt-23/result.json](../../experiments/all8-rerun-2026-12-07/stage-1/con/runs/a8-c-slt-23/result.json) |
| add-24 | [experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/add-24/client/cells/a8-g-add-24/cell.json](../../experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/add-24/client/cells/a8-g-add-24/cell.json)<br>[experiments/all8-rerun-2026-12-07/stage-1/con/runs/a8-c-add-24/result.json](../../experiments/all8-rerun-2026-12-07/stage-1/con/runs/a8-c-add-24/result.json) |
| xori-24 | [experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/xori-24/client/cells/a8-g-xori-24/cell.json](../../experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/xori-24/client/cells/a8-g-xori-24/cell.json)<br>[experiments/all8-rerun-2026-12-07/stage-1/con/runs/a8-c-xori-24/result.json](../../experiments/all8-rerun-2026-12-07/stage-1/con/runs/a8-c-xori-24/result.json) |
| srai-24 | [experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/srai-24/client/cells/a8-g-srai-24/cell.json](../../experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/srai-24/client/cells/a8-g-srai-24/cell.json)<br>[experiments/all8-rerun-2026-12-07/stage-1/con/runs/a8-c-srai-24/result.json](../../experiments/all8-rerun-2026-12-07/stage-1/con/runs/a8-c-srai-24/result.json) |
| jalr-24 | [experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/jalr-24/client/cells/a8-g-jalr-24/cell.json](../../experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/jalr-24/client/cells/a8-g-jalr-24/cell.json)<br>[experiments/all8-rerun-2026-12-07/stage-1/con/runs/a8-c-jalr-24/result.json](../../experiments/all8-rerun-2026-12-07/stage-1/con/runs/a8-c-jalr-24/result.json) |
| sw-24 | [experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/sw-24/client/cells/a8-g-sw-24/cell.json](../../experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/sw-24/client/cells/a8-g-sw-24/cell.json)<br>[experiments/all8-rerun-2026-12-07/stage-1/con/runs/a8-c-sw-24/result.json](../../experiments/all8-rerun-2026-12-07/stage-1/con/runs/a8-c-sw-24/result.json) |
| bge-24 | [experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/bge-24/client/cells/a8-g-bge-24/cell.json](../../experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/bge-24/client/cells/a8-g-bge-24/cell.json)<br>[experiments/all8-rerun-2026-12-07/stage-1/con/runs/a8-c-bge-24/result.json](../../experiments/all8-rerun-2026-12-07/stage-1/con/runs/a8-c-bge-24/result.json) |
| andi-24 | [experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/andi-24/client/cells/a8-g-andi-24/cell.json](../../experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/andi-24/client/cells/a8-g-andi-24/cell.json)<br>[experiments/all8-rerun-2026-12-07/stage-1/con/runs/a8-c-andi-24/result.json](../../experiments/all8-rerun-2026-12-07/stage-1/con/runs/a8-c-andi-24/result.json) |
| sb-24 | [experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/sb-24/client/cells/a8-g-sb-24/cell.json](../../experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/sb-24/client/cells/a8-g-sb-24/cell.json)<br>[experiments/all8-rerun-2026-12-07/stage-1/con/runs/a8-c-sb-24/result.json](../../experiments/all8-rerun-2026-12-07/stage-1/con/runs/a8-c-sb-24/result.json) |
| slt-24 | [experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/slt-24/client/cells/a8-g-slt-24/cell.json](../../experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/slt-24/client/cells/a8-g-slt-24/cell.json)<br>[experiments/all8-rerun-2026-12-07/stage-1/con/runs/a8-c-slt-24/result.json](../../experiments/all8-rerun-2026-12-07/stage-1/con/runs/a8-c-slt-24/result.json) |

Generated by `report/all8-rerun-2026-12-07/tools/paper_data.py` from `report/all8-rerun-2026-12-07/raw/raw-index.csv` at Fri Dec 11 20:54:51 PST 2026.
