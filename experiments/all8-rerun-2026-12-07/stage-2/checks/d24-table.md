### Draw 24 (all-8)

| Case | Prop. | BH alone | BH-S T = 450 | BH-S T = 600 | BH-S+ (C, T = 600) |
|---|---|---|---|---|---|
| ADD | RD | 453 | 499 | 453 | 453 |
| ADD | PC | 1,553 | 496 | 659 | 665 |
| XORI | RD | 475 | 517 | 475 | 475 |
| XORI | PC | 1,493 | 496 | 660 | 665 |
| SRAI | RD | 668 | 547 | 754 | 794 |
| SRAI | PC | 1,729 | 499 | 661 | 669 |
| JALR | RD | — | **514** | **678** | **680** |
| JALR | PC | 293 | 293 | 293 | 293 |
| SW | RD | 68 | 68 | 68 | 68 |
| SW | PC | — | **555** | **713** | **712** |
| BGE | RD | — | — | — | **1,035** |
| BGE | PC | — | — | — | **1,035** |
| ANDI | RD | 536 | 499 | 536 | 536 |
| ANDI | PC | 1,445 | 496 | 658 | 663 |
| SB | RD | 69 | 69 | 69 | 69 |
| SB | PC | 385 | 385 | 385 | 385 |
| SLT | RD | 67 | 67 | 67 | 67 |
| SLT | PC | 320 | 320 | 320 | 320 |
| **Proved (of 18)** | | 14 | 16 | 16 | 18 |
| **Total time of the nine instructions (s)** | | 12,324 | 5,637 | 6,626 | 5,920 |

- BH-S T = 450 — BH-S T = 450 open: BGE RD (pool: undetermined); BGE PC (pool: undetermined)
- BH-S T = 600 — BH-S T = 600 open: BGE RD (pool: undetermined); BGE PC (pool: undetermined)
- BH-S+ (C, T = 600) — s2c-d24-add: end closed_by_F_before_L; credits {'pc': 'F', 'rd': 'F'}
- BH-S+ (C, T = 600) — s2c-d24-xori: end closed_by_F_before_L; credits {'pc': 'F', 'rd': 'F'}
- BH-S+ (C, T = 600) — s2c-d24-srai: end closed_during_learning; credits {'pc': 'F', 'rd': 'F'}
- BH-S+ (C, T = 600) — s2c-d24-jalr: end closed_by_F_before_L; credits {'pc': 'F', 'rd': 'F'}
- BH-S+ (C, T = 600) — s2c-d24-sw: end closed_by_F_before_L; credits {'pc': 'F', 'rd': 'F'}
- BH-S+ (C, T = 600) — s2c-d24-bge: end retry:closed; credits {'pc': 'retry', 'rd': 'retry'}
- BH-S+ (C, T = 600) — s2c-d24-andi: end closed_by_F_before_L; credits {'pc': 'F', 'rd': 'F'}

