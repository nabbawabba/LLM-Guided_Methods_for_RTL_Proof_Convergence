### Draw 26 (all-8)

| Case | Prop. | BH alone | BH-S T = 450 | BH-S T = 600 | BH-S+ (C, T = 600) |
|---|---|---|---|---|---|
| ADD | RD | 334 | 334 | 334 | 334 |
| ADD | PC | 1,482 | 491 | 651 | 658 |
| XORI | RD | 485 | 498 | 485 | 485 |
| XORI | PC | 1,596 | 491 | 652 | 657 |
| SRAI | RD | 593 | 642 | 593 | 593 |
| SRAI | PC | 1,429 | 490 | 651 | 657 |
| JALR | RD | — | **506** | **669** | **671** |
| JALR | PC | 247 | 247 | 247 | 247 |
| SW | RD | 69 | 69 | 69 | 69 |
| SW | PC | — | **550** | **711** | **713** |
| BGE | RD | — | — | — | **1,035** |
| BGE | PC | — | — | — | **1,035** |
| ANDI | RD | 514 | 493 | 514 | 514 |
| ANDI | PC | 1,310 | 491 | 652 | 657 |
| SB | RD | 69 | 69 | 69 | 69 |
| SB | PC | — | **497** | **657** | **662** |
| SLT | RD | 68 | 68 | 68 | 68 |
| SLT | PC | 402 | 402 | 402 | 402 |
| **Proved (of 18)** | | 13 | 16 | 16 | 18 |
| **Total time of the nine instructions (s)** | | 13,419 | 5,878 | 6,845 | 6,112 |

- BH-S T = 450 — BH-S T = 450 open: BGE RD (pool: undetermined); BGE PC (pool: undetermined)
- BH-S T = 600 — BH-S T = 600 open: BGE RD (pool: undetermined); BGE PC (pool: undetermined)
- BH-S+ (C, T = 600) — s2c-d26-add: end closed_by_F_before_L; credits {'pc': 'F', 'rd': 'F'}
- BH-S+ (C, T = 600) — s2c-d26-xori: end closed_by_F_before_L; credits {'pc': 'F', 'rd': 'F'}
- BH-S+ (C, T = 600) — s2c-d26-srai: end closed_during_learning; credits {'pc': 'F', 'rd': 'F'}
- BH-S+ (C, T = 600) — s2c-d26-jalr: end closed_by_F_before_L; credits {'pc': 'F', 'rd': 'F'}
- BH-S+ (C, T = 600) — s2c-d26-sw: end closed_by_F_before_L; credits {'pc': 'F', 'rd': 'F'}
- BH-S+ (C, T = 600) — s2c-d26-bge: end retry:closed; credits {'pc': 'retry', 'rd': 'retry'}
- BH-S+ (C, T = 600) — s2c-d26-andi: end closed_by_F_before_L; credits {'pc': 'F', 'rd': 'F'}
- BH-S+ (C, T = 600) — s2c-d26-sb: end closed_by_F_before_L; credits {'pc': 'F', 'rd': 'F'}

