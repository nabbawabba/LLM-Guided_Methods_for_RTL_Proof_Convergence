### Draw 27 (all-8)

| Case | Prop. | BH alone | BH-S T = 450 | BH-S T = 600 | BH-S+ (C, T = 600) |
|---|---|---|---|---|---|
| ADD | RD | 476 | 497 | 476 | 476 |
| ADD | PC | 1,499 | 496 | 655 | 660 |
| XORI | RD | 441 | 441 | 441 | 441 |
| XORI | PC | 1,231 | 496 | 653 | 661 |
| SRAI | RD | 660 | 612 | 749 | 728 |
| SRAI | PC | 1,754 | 494 | 654 | 658 |
| JALR | RD | — | **505** | **671** | **675** |
| JALR | PC | 279 | 279 | 279 | 279 |
| SW | RD | 68 | 68 | 68 | 68 |
| SW | PC | 253 | 253 | 253 | 253 |
| BGE | RD | — | — | — | **965** |
| BGE | PC | — | — | — | **965** |
| ANDI | RD | 528 | 494 | 528 | 528 |
| ANDI | PC | 941 | 495 | 653 | 658 |
| SB | RD | 69 | 69 | 69 | 69 |
| SB | PC | 537 | 492 | 537 | 537 |
| SLT | RD | 67 | 67 | 67 | 67 |
| SLT | PC | 430 | 430 | 430 | 430 |
| **Proved (of 18)** | | 15 | 16 | 16 | 18 |
| **Total time of the nine instructions (s)** | | 10,247 | 5,580 | 6,403 | 5,569 |

- BH-S T = 450 — BH-S T = 450 open: BGE RD (pool: undetermined); BGE PC (pool: undetermined)
- BH-S T = 600 — BH-S T = 600 open: BGE RD (pool: undetermined); BGE PC (pool: undetermined)
- BH-S+ (C, T = 600) — s2c-d27-add: end closed_by_F_before_L; credits {'pc': 'F', 'rd': 'F'}
- BH-S+ (C, T = 600) — s2c-d27-xori: end closed_by_F_before_L; credits {'pc': 'F', 'rd': 'F'}
- BH-S+ (C, T = 600) — s2c-d27-srai: end closed_during_learning; credits {'pc': 'F', 'rd': 'F'}
- BH-S+ (C, T = 600) — s2c-d27-jalr: end closed_by_F_before_L; credits {'pc': 'F', 'rd': 'F'}
- BH-S+ (C, T = 600) — s2c-d27-bge: end retry:closed; credits {'pc': 'retry', 'rd': 'retry'}
- BH-S+ (C, T = 600) — s2c-d27-andi: end closed_by_F_before_L; credits {'pc': 'F', 'rd': 'F'}

