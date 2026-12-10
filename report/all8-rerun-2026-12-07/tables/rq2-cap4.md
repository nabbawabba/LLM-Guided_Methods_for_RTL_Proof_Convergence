**Table 4 (all-8 rerun). More helper rounds in the same budget: BH and M3 at cap 4** (seconds on the case clock; RD / PC; "—" = not proved).

| Unit | Rounds (req. / prod.) | Helpers certified (per round) | Round ends (s) | BH RD / PC | M3 RD / PC | M3 final dispatch (s) | Final limit (s) | End | vs cap 2 (draws 22–24) |
|---|---|---|---|---|---|---|---|---|---|
| add-31 | 2 / 2 | 4 (2, 2) | 206, 412 | 489 / 668 | 509 / 621 | 501 | 1,274 | `child_retry:proved_under_certified_h` | n/a (no 3rd round) |
| xori-31 | 2 / 2 | 4 (2, 2) | 235, 459 | 539 / — | 564 / 1,261 | 551 | 1,224 | `child_retry:proved_under_certified_h` | n/a (no 3rd round) |
| sw-31 † | 1 / 1 | 1 (1) | 252 | 69 / — | 69 / — | 569 | 1,206 | `stock_fork:root` | n/a (no 3rd round) |
| bge-31 | 4 / 4 | 7 (2, 1, 2, 2) | 240, 439, 655, 1,077 | — / — | — / — | 1,276 | 500 | `cap_reached` | no change |
| jalr-31 | 4 / 4 | 6 (1, 2, 1, 2) | 239, 496, 717, 1,058 | — / 308 | — / 308 | 1,190 | 585 | `cap_reached` | no change |
| add-32 | 2 / 2 | 4 (2, 2) | 255, 477 | 556 / 820 | 577 / 817 | 569 | 1,207 | `child_retry:proved_under_certified_h` | n/a (no 3rd round) |
| xori-32 | 2 / 2 | 4 (2, 2) | 277, 518 | 597 / 858 | 618 / 840 | 610 | 1,166 | `child_retry:proved_under_certified_h` | n/a (no 3rd round) |
| sw-32 | 3 / 3 | 6 (2, 2, 2) | 202, 405, 671 | 69 / 777 | 69 / 852 | 833 | 943 | `batch3_retry:proved_under_certified_h` | no change |
| bge-32 † | 1 / 1 | 1 (1) | 344 | — / — | — / — | 542 | 1,234 | `stock_fork:root` | n/a (no 3rd round) |
| jalr-32 | 4 / 4 | 8 (2, 2, 2, 2) | 209, 419, 652, 1,247 | — / 279 | — / 154 | 1,548 | 228 | `cap_reached` | no change |
| bge-33 | 4 / 3 | 6 (2, 2, 2, 0) | 183, 385, 665, 1,045 | — / — | — / — | 1,102 | 674 | `cap_reached` | no change |
| bge-34 † | 1 / 1 | 1 (1) | 367 | — / — | — / — | 469 | 1,306 | `stock_fork:root` | n/a (no 3rd round) |
| bge-35 | 3 / 3 | 6 (2, 2, 2) | 233, 463, 739 | 821 / 821 | 885 / 885 | 876 | 900 | `batch3_retry:proved_under_certified_h` | gained (RD, PC) |

Notes.

- Source: `experiments/all8-rerun-2026-12-07/stage-3/checks/rq2-show-20261208.txt` (determination stamps); the cap-2 comparison uses the Table 1 records of draws 22–24 (`experiments/all8-rerun-2026-12-07/stage-2/pools/d<d>-p2list.json`, `experiments/all8-rerun-2026-12-07/stage-1/m2c/cells/a8-m2c-<ins>-<d>/audit.json`).
- "—" = not proved by second 1,800.
- Rounds: requested / produced as in the listing. Helpers certified: sum of the listing's helpers per round (equals the M3 helpers imported in every unit unless noted below).
- vs cap 2: `gained` = proves a property that none of the three cap-2 draws proves for that method; `later` = a property proved in both is more than 300 s later than the slowest cap-2 time; otherwise `no change`; `n/a (no 3rd round)` = fewer than 3 rounds used (including fork units, end `stock_fork`). Shown once when BH and M3 agree.
- † sw-31: fork route at 254 s; helper still pending at the fork: `h_sw_retire_pc_plus4`. BH arm credited RD 69 s (stage p0); M2 arm credited RD 69 s (stage p0) (BH column from `pair.arms.bh.credited` in `experiments/all8-rerun-2026-12-07/stage-3/tools-global/q/roots/sw-31/client/cells/a8q-g-sw-31/cell.json`; the listing shows 69 / —).
- † bge-32: fork route at 347 s; helper still pending at the fork: `h_pc_shift_consistent`. BH arm credited nothing; M2 arm credited nothing (BH column from `pair.arms.bh.credited` in `experiments/all8-rerun-2026-12-07/stage-3/tools-global/q/roots/bge-32/client/cells/a8q-g-bge-32/cell.json`; the listing shows n/a / n/a).
- † bge-34: fork route at 369 s; helper still pending at the fork: `h_pc_serial_consistency`. BH arm credited nothing; M2 arm credited nothing (BH column from `pair.arms.bh.credited` in `experiments/all8-rerun-2026-12-07/stage-3/tools-global/q/roots/bge-34/client/cells/a8q-g-bge-34/cell.json`; the listing shows n/a / n/a).
- Cross-check of the listing against the local per-unit records (BH: `pair.arms.bh.credited` of the global cell; M3: `recomputed.credit` of the M3 audit); the table keeps the listing values. Listing = stamped determination time read from the server; local cell record (`pair.arms.bh.credited`, stage final-shared) = a later time of the same call. Differences: add-31 BH PC listing 668, record 673.9 (`experiments/all8-rerun-2026-12-07/stage-3/tools-global/q/roots/add-31/client/cells/a8q-g-add-31/cell.json`, stage final-shared); add-32 BH PC listing 820, record 824.9 (`experiments/all8-rerun-2026-12-07/stage-3/tools-global/q/roots/add-32/client/cells/a8q-g-add-32/cell.json`, stage final-shared); xori-32 BH PC listing 858, record 863.7 (`experiments/all8-rerun-2026-12-07/stage-3/tools-global/q/roots/xori-32/client/cells/a8q-g-xori-32/cell.json`, stage final-shared).
